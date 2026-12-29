from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from core.config import logger
from core.security import get_client_ip
from core.utils import get_crm_timezone
from dependencies.auth import (
    request_module_codes, require_commercial_tenant, require_module, require_roles, verify_csrf,
)
from dependencies.db import get_db
from models import ChatMessageModel, ConversationModel, UserModel
from schemas.core_crm import ChatRequest
from services.audit import record_audit_event
from services.external import AIService
from services.external.gemini import AssistantUnavailable
from services.business_insights import (
    BusinessAnswer, BusinessQuestion, DirectoryCountAnswer, RecentCustomersAnswer, business_answer,
)
from services.assistant_questions import help_text, local_question
from services.commercial_metrics import Review
from services.daily_brief import DailyBrief, daily_brief
from services.contact_guidance import ContactPlan, ContactQuestion, contact_plan
from services.commercial_advice import add_advice, still_authorized
from services.modules import business_insights_enabled, get_enabled_module_codes

router = APIRouter()
require_core_module = require_module("CORE")


BusinessResponse = BusinessAnswer | RecentCustomersAnswer | DirectoryCountAnswer | Review | DailyBrief | ContactPlan


@router.post("/api/intelligence/ask", response_model=BusinessResponse,
             dependencies=[Depends(verify_csrf), Depends(require_core_module), Depends(require_module("COMMERCE"))])
def ask_business(
    question: BusinessQuestion | ContactQuestion, request: Request, response: Response,
    user: UserModel = Depends(require_roles("OWNER_ADMIN")),
    db: Session = Depends(get_db),
):
    if request.query_params:
        raise HTTPException(422, "Unexpected query parameters")
    response.headers["Cache-Control"] = "private, no-store"
    return _read_business(question, request, user, db)


def _read_business(question, request, user, db):
    """Both entry points recheck the owner, modules and tenant before any query."""
    headers = {"Cache-Control": "private, no-store"}

    def audit(outcome):
        record_audit_event(db, "BUSINESS_QUERY", "intelligence", outcome,
                           actor=user, resource_id=question.intent)

    modules = request_module_codes(request, user, db)
    if not business_insights_enabled(user, modules):
        audit("DENIED")
        raise HTTPException(403, "Business insights disabled", headers=headers)
    try:
        tenant, uid = user.tenant_id, user.id
        if isinstance(question, ContactQuestion):
            result = contact_plan(db, user, modules, question)
        elif question.intent == "daily_brief":
            result = daily_brief(db, user, modules, question.locale)
        else:
            now = datetime.now(get_crm_timezone())
            result = business_answer(db, tenant, question, now)
            if question.intent == "next_steps":
                add_advice(db, tenant, now, result, question.locale == "es")
        if question.intent in ("contact_plan", "daily_brief", "next_steps") and not still_authorized(db, request, uid, tenant):
            audit("DENIED")
            raise HTTPException(403, "Business insights disabled", headers=headers)
        if question.intent == "next_steps":
            record_audit_event(db, "BUSINESS_ADVICE", "intelligence", "SUCCESS",
                               actor=user, resource_id=result.ai_status, commit=False)
    except HTTPException:
        raise
    except Exception as error:
        db.rollback()
        logger.error("Business query unavailable (%s)", type(error).__name__)
        audit("ERROR")
        raise HTTPException(503, "Business data unavailable", headers=headers) from None
    audit("SUCCESS")
    return result


# --- CONVERSATIONS & NURA ASSISTANT ---
@router.get("/api/conversations", dependencies=[Depends(require_core_module)])
def listar_conversaciones(current_user: UserModel = Depends(require_commercial_tenant), db: Session = Depends(get_db)):
    convs = (
        db.query(ConversationModel)
        .filter(
            ConversationModel.tenant_id == current_user.tenant_id,
            ConversationModel.user_id == current_user.id
        )
        .order_by(ConversationModel.updated_at.desc())
        .all()
    )
    return [{"id": c.id, "title": c.title, "updated_at": c.updated_at} for c in convs]


@router.post("/api/conversations", dependencies=[Depends(verify_csrf), Depends(require_core_module)])
def crear_conversacion(payload: dict, current_user: UserModel = Depends(require_commercial_tenant), db: Session = Depends(get_db)):
    nueva = ConversationModel(
        tenant_id=current_user.tenant_id,
        user_id=current_user.id,
        title=str(payload.get("title", "New Consultation"))[:60]
    )
    db.add(nueva)
    db.commit()
    db.refresh(nueva)
    return {"id": nueva.id, "title": nueva.title}


@router.get("/api/conversations/{conv_id}/messages", dependencies=[Depends(require_core_module)])
def obtener_mensajes(conv_id: int, current_user: UserModel = Depends(require_commercial_tenant), db: Session = Depends(get_db)):
    conv = (
        db.query(ConversationModel)
        .filter(
            ConversationModel.id == conv_id,
            ConversationModel.tenant_id == current_user.tenant_id,
            ConversationModel.user_id == current_user.id
        )
        .first()
    )
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    msgs = (
        db.query(ChatMessageModel)
        .filter(
            ChatMessageModel.tenant_id == current_user.tenant_id,
            ChatMessageModel.conversation_id == conv_id
        )
        .order_by(ChatMessageModel.created_at.asc(), ChatMessageModel.id.asc())
        .all()
    )
    return [{"role": m.role, "content": m.content, "created_at": m.created_at} for m in msgs]


@router.delete("/api/conversations/{conv_id}", dependencies=[Depends(verify_csrf), Depends(require_core_module)])
def eliminar_conversacion(conv_id: int, current_user: UserModel = Depends(require_commercial_tenant), db: Session = Depends(get_db)):
    conv = (
        db.query(ConversationModel)
        .filter(
            ConversationModel.id == conv_id,
            ConversationModel.tenant_id == current_user.tenant_id,
            ConversationModel.user_id == current_user.id
        )
        .first()
    )
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    db.delete(conv)
    db.commit()
    return {"message": "Deleted"}


@router.post("/chat-ejecutivo", dependencies=[Depends(verify_csrf), Depends(require_core_module)])
def chat_ejecutivo(
    req: ChatRequest,
    request: Request,
    current_user: UserModel = Depends(require_commercial_tenant),
    db: Session = Depends(get_db)
):
    ip = get_client_ip(request)
    try:
        user_tenant_id = current_user.tenant_id
        user_id = current_user.id
        user_role = current_user.role
        user_is_superadmin = bool(current_user.is_superadmin)

        conv_id = req.conversation_id
        prior_messages_snapshot = []
        if conv_id is not None:
            owned = db.query(ConversationModel).filter_by(
                id=conv_id, tenant_id=user_tenant_id, user_id=user_id)
            if not owned.first():
                raise HTTPException(status_code=403, detail="Unauthorized conversation")
        # Never pass a directory request or its answer to the external model,
        # even if the pilot is unavailable or the database read fails.
        local = local_question(req.mensaje, req.topic)
        if local:
            intent, locale = local
            metadata = {}
            if intent == "help":
                modules = request_module_codes(request, current_user, db)
                reply = help_text(locale, business_insights_enabled(current_user, modules), modules)
            elif intent == "clarify_contact":
                reply = ("Para consultar a una persona, abre su ficha en Clientes y elige «Cómo abordarlo». "
                         "Para ver las prioridades, pregunta «¿A quién doy seguimiento hoy?»." if locale == "es" else
                         "Open a profile in Customers and choose “How to follow up”. "
                         "For priorities, ask “Who should I follow up with today?”")
                intent = "clarify"
            elif intent == "clarify_metric":
                reply = ("¿Quieres consultar ventas o cobros? Puedo comparar este mes con el mismo periodo "
                         "del anterior, o consultar hoy y el mes pasado completo." if locale == "es" else
                         "Sales or receipts? I can compare this month with the same period last month, "
                         "or show today and the full previous month.")
                intent = "clarify"
            elif intent == "clarify":
                reply = ("¿Quieres el total de Clientes o los registros de los últimos 7 días? "
                         "Todavía no puedo aplicar ese filtro." if locale == "es" else
                         "I can show the directory total or registrations from the last 7 days. "
                         "That filter is not available yet.")
            else:
                model = ContactQuestion if intent == "contact_plan" else BusinessQuestion
                question = model(intent=intent, locale=locale)
                result = _read_business(question, request, current_user, db)
                reply = result.answer
                if isinstance(result, ContactPlan):
                    metadata["review"] = result.model_dump(mode="json", exclude={"answer"})
                elif isinstance(result, DailyBrief):
                    metadata["review"] = result.model_dump(mode="json", include={"source", "timezone", "as_of_utc"})
                elif isinstance(result, Review):
                    metadata["review"] = result.model_dump(mode="json", exclude={"figures", "answer"})
                    if intent.endswith(("_sales", "_receipts")):
                        metadata["topic"] = intent.rsplit("_", 1)[1]
            return JSONResponse(
                {"conversation_id": conv_id, "respuesta": reply, "transient": True,
                 "source": "directory" if intent == "total_customers" else intent, **metadata},
                headers={"Cache-Control": "private, no-store"},
            )

        if conv_id is not None:
            rows = (db.query(ChatMessageModel.role, ChatMessageModel.content)
                    .filter_by(tenant_id=user_tenant_id, conversation_id=conv_id)
                    .order_by(ChatMessageModel.created_at.desc(), ChatMessageModel.id.desc())
                    .limit(10).all())
            prior_messages_snapshot = [
                SimpleNamespace(role=row.role, content=row.content) for row in reversed(rows)
            ]

        enabled_modules = get_enabled_module_codes(
            db, user_tenant_id, is_superadmin=user_is_superadmin,
        )
        # Release the DB connection while waiting. Commit a complete turn only
        # after a usable reply so a failed request can be retried without duplicates.
        db.commit()
        try:
            respuesta_texto = AIService.generate_reply(
                user_message=req.mensaje, prior_messages=prior_messages_snapshot,
                user_role=user_role, enabled_modules=enabled_modules,
            )
        except AssistantUnavailable as exc:
            record_audit_event(db, "AI_CHAT_REQUEST", "chat", "ERROR", actor=current_user,
                               resource_id=str(conv_id) if conv_id is not None else None, ip_address=ip)
            logger.warning("Assistant unavailable (%s)", str(exc))
            raise HTTPException(status_code=503, detail="Assistant unavailable") from None

        if conv_id is None:
            conv = ConversationModel(tenant_id=user_tenant_id, user_id=user_id,
                                     title=req.mensaje[:30] + "...")
            db.add(conv)
            db.flush()
            conv_id = conv.id
        elif not owned.update({"updated_at": datetime.now(timezone.utc)}, synchronize_session=False):
            db.rollback()
            raise HTTPException(status_code=404, detail="Conversation no longer available")

        for role, content in (("user", req.mensaje), ("executive", respuesta_texto)):
            db.add(ChatMessageModel(tenant_id=user_tenant_id, conversation_id=conv_id,
                                    role=role, content=content))
        db.commit()
        record_audit_event(
            db, "AI_CHAT_REQUEST", "chat", "SUCCESS",
            actor=current_user, resource_id=str(conv_id), ip_address=ip,
            details={"msg_len": len(req.mensaje), "role": user_role}, commit=True
        )
        return {"conversation_id": conv_id, "respuesta": respuesta_texto}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Chat error: {type(e).__name__}")
        raise HTTPException(status_code=500, detail="Error processing consultation.")
