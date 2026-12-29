"""INT-16. Local, read-only contact coaching from the ranked My Day queue."""
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from core.config import CLOSED_LEAD_STAGES
from core.utils import get_crm_timezone
from models import (CommerceQuoteModel as Quote, CommerceSale as Sale, CustomerModel as Customer,
                    InteractionModel as Event, LeadModel as Lead)
from services.daily_queue import get_daily_queue
from services.intelligence import utc


class ContactRef(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["customer", "lead"]
    id: int = Field(gt=0, le=2147483647)


class ContactQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Literal["contact_plan"]
    locale: Literal["es", "en"] = "es"
    contact: ContactRef | None = None


class Guidance(ContactRef):
    name: str
    title: str
    evidence: str
    approach: str
    draft: str | None


class ContactPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["contact_plan"] = "contact_plan"
    engine: Literal["local"] = "local"
    source: str
    timezone: str
    as_of_utc: datetime
    answer: str
    items: list[Guidance] = Field(max_length=5)


QUOTE_TYPES = {"accepted", "deal", "expiry"}
SUPPORTED = QUOTE_TYPES | {"customer", "lead", "sale", "opportunity", "missed"}


def _people(db, tenant, tasks):
    """Resolve conversions by explicit tenant links only, never a phone, name or overlapping ID."""
    cids, lids, qids = set(), set(), set()
    for task in tasks.values():
        kind, key = task["entity_type"], task["entity_id"]
        if kind in QUOTE_TYPES:
            qids.add(key)
        elif kind == "lead":
            lids.add(key)
        elif kind == "customer":
            cids.add(key)
        else:
            cids.add(task["customer_id"])
    quotes = {}
    if qids:
        for row in db.query(Quote.id, Quote.customer_id, Quote.lead_id, Quote.valid_until, Quote.status).filter(
                Quote.tenant_id == tenant, Quote.id.in_(qids)):
            quotes[row.id] = row
            if row.customer_id:
                cids.add(row.customer_id)
            elif row.lead_id:
                lids.add(row.lead_id)
    leads = {}
    if lids:
        for row in db.query(Lead.id, Lead.stage, Lead.full_name, Lead.first_name, Lead.converted_customer_id).filter(
                Lead.tenant_id == tenant, Lead.id.in_(lids)):
            leads[row.id] = row
            if row.converted_customer_id:
                cids.add(row.converted_customer_id)
    customers = {}
    if cids:
        customers = {row.id: row for row in db.query(Customer.id, Customer.full_legal_name, Customer.first_name).filter(
            Customer.tenant_id == tenant, Customer.status == "ACTIVE", Customer.id.in_(cids))}

    def resolve(task):
        kind, key = task["entity_type"], task["entity_id"]
        cid = key if kind == "customer" else task.get("customer_id")
        lid = key if kind == "lead" else None
        quote = quotes.get(key) if kind in QUOTE_TYPES else None
        if kind in QUOTE_TYPES:
            states = ("closed_won",) if kind == "accepted" else ("quoted", "follow_up")
            if not quote or quote.status not in states:
                return None
            cid, lid = quote.customer_id, quote.lead_id
        if lid:
            lead = leads.get(lid)
            if not lead:
                return None
            cid = lead.converted_customer_id
            if not cid:
                if lead.stage in CLOSED_LEAD_STAGES:
                    return None
                return ("lead", lid), lead.full_name, lead.first_name, quote
            if kind == "lead":
                return None
        customer = customers.get(cid)
        if customer:
            return ("customer", cid), customer.full_legal_name, customer.first_name, quote
        return None

    return resolve


def _guide(task, reason, quote, now, es):
    """Only structured evidence reaches the card. Outbound text is a separate closed template."""
    def tr(a, b):
        return a if es else b

    def day(d):
        return d.strftime("%d/%m/%Y" if es else "%m/%d/%Y")

    def when(value):
        local = utc(value).astimezone(now.tzinfo)
        return day(local) + local.strftime(" · %H:%M")

    kind = task["entity_type"]
    at = task.get("next_action_at")
    ref = task.get("reference_code", "")
    if kind == "sale":
        # A queue amount can include upcoming installments as well as late ones.
        # Show only the first unpaid date. Never present their sum as overdue.
        due = date.fromisoformat(task["due_date"])
        if reason == "payment_late":
            label = tr("Revisa el pago vencido", "Review the overdue payment")
        elif reason == "payment_today":
            label = tr("Verifica el pago de hoy", "Check today's payment")
        else:
            label = tr("Prepara el próximo vencimiento", "Prepare for the next due date")
        return (label, ref + " · " + tr("Primera cuota pendiente ", "First unpaid installment ") + day(due),
                tr("Verifica el último recibo y la fecha acordada antes de contactar al cliente.",
                   "Check the latest receipt and agreed date before reaching out."),
                tr("¿Te viene bien que revisemos juntos la próxima fecha de tu plan de pagos?",
                   "Would you like to go over the next date in your payment plan?"))
    if kind == "accepted":
        attended = reason == "attended"
        return (tr("Confirma el siguiente paso", "Confirm the next step"),
                ref + " · " + (tr("Cita atendida y cotización aceptada sin venta vinculada",
                                  "Visit attended and accepted quote without a linked sale") if attended else
                               tr("Cotización aceptada sin venta vinculada", "Accepted quote without a linked sale")),
                tr("Comprueba si ya se concretó la operación. Si sigue pendiente, acuerda una fecha y confirma las condiciones.",
                   "Check whether the sale already took place. If it is pending, agree on a date and confirm the terms."),
                tr("Gracias por tu visita. ¿Coordinamos el siguiente paso de tu cotización?",
                   "Thanks for visiting. Shall we plan the next step for your quote?") if attended else
                tr("Gracias por aceptar la cotización. ¿Qué fecha te conviene para continuar?",
                   "Thank you for accepting the quote. What date would work for you to move forward?"))
    if kind in ("deal", "expiry"):
        until = quote.valid_until
        if until and until < now.date():
            return (tr("Revisa la vigencia", "Review the terms"),
                    ref + " · " + tr("Venció el ", "Expired on ") + day(until),
                    tr("Verifica precio y disponibilidad antes de ofrecer una cotización actualizada.",
                       "Check price and availability before offering an updated quote."), None)
        if reason == "expiry" or task.get("expires_soon"):
            if not until:
                return None
            return (tr("Resuelve dudas antes del vencimiento", "Address questions before expiry"),
                    ref + " · " + tr("Vence el ", "Expires on ") + day(until),
                    tr("Pregunta qué falta para decidir. Revisa la vigencia antes de prometer condiciones nuevas.",
                       "Ask what is holding up the decision. Check validity before promising new terms."),
                    tr(f"Tu cotización vence el {day(until)}. ¿Te ayudo a revisar algún detalle antes de esa fecha?",
                       f"Your quote expires on {day(until)}. Can I help clarify anything before then?"))
        if at and utc(at).astimezone(now.tzinfo).date() > now.date():
            return None
        return (tr("Retoma la cotización", "Follow up on the quote"),
                ref + " · " + (tr("Seguimiento ", "Follow-up ") + when(at) if at else
                               tr("Sin avances en 72 horas", "No progress in 72 hours")),
                tr("Pregunta si la duda es sobre el alcance, el precio o los tiempos. Acuerda una fecha de respuesta.",
                   "Ask about scope, pricing or timing, then agree on a follow-up date."),
                tr("¿Tienes dudas sobre lo que incluye la propuesta, el precio o los tiempos?",
                   "Do you have questions about the scope, price or timing of the proposal?"))
    if reason == "missed":
        return (tr("Ofrece reagendar", "Offer to rebook"),
                tr("Cita sin asistencia ni nueva fecha", "Missed visit without a new booking") + " · " + when(task["at"]),
                tr("Ofrece dos horarios disponibles y espera a que elija uno.",
                   "Offer two available times and wait for a choice."),
                tr("¿Te gustaría reagendar tu cita? Puedo compartirte dos opciones de horario.",
                   "Would you like to reschedule? I can share two possible times."))
    if reason == "after_visit":
        return (tr("Da seguimiento a la visita", "Follow up after the visit"),
                tr("Visita sin venta posterior ni seguimiento programado", "Visit with no later sale or scheduled follow-up") +
                " · " + when(task["at"]),
                tr("Pregunta cómo le fue y ofrece aclarar dudas antes de proponer otra cita.",
                   "Ask how it went and address questions before proposing another visit."),
                tr("Gracias por tu visita. ¿Te quedó alguna duda en la que pueda ayudarte?",
                   "Thanks for visiting. Is there anything I can clarify for you?"))
    if reason == "return":
        bought = utc(task["at"]).astimezone(now.tzinfo).date()
        return (tr("Retoma la relación", "Reconnect"),
                tr("Última compra registrada ", "Last recorded purchase ") + day(bought),
                tr("Pregunta cómo le fue con la compra y si necesita apoyo. Confirma el interés antes de cotizar.",
                   "Ask how the purchase worked out and whether support is needed before proposing another quote."),
                tr("¿Cómo te fue con tu última compra? Me gustaría saber si hay algo en lo que pueda ayudarte.",
                   "How did your last purchase work out? Is there anything I can help with?"))
    if reason == "idle" and at:
        return None
    if at and task.get("activity_type") == "MEETING":
        if reason == "overdue":
            return (tr("Verifica el resultado de la cita", "Check the visit outcome"), when(at),
                    tr("Revisa si asistió antes de proponer otra fecha.", "Check attendance before proposing a new date."), None)
        return (tr("Prepara la cita", "Prepare for the appointment"), when(at),
                tr("Revisa el historial y confirma el horario si hace falta.", "Review the history and confirm the time if needed."),
                tr("¿Sigue bien para ti el horario de la cita de hoy?", "Does today's appointment time still work for you?"))
    if reason in ("idle", "overdue", "follow_up"):
        evidence = (tr("Seguimiento ", "Follow-up ") + when(at) if at else
                    tr("Más de 72 horas sin contacto registrado", "No contact recorded in over 72 hours"))
        return (tr("Retoma la conversación", "Resume the conversation"), evidence,
                tr("Revisa el último acuerdo. Pregunta si sigue interesado y deja un siguiente paso claro.",
                   "Review the last agreement. Check for continued interest and agree on a next step."),
                tr("¿Te gustaría retomar la conversación? Dime qué horario te funciona mejor.",
                   "Would you like to pick up our conversation? What time works best for you?"))
    return None


def _greeting(first, es):
    given = (first or "").strip().split()
    short = given[0] if given and given[0].isalpha() else ""
    return ("Hola" if es else "Hi") + (" " + short if short else "") + ". "


def _introductions(db, tenant, now, requested, limit, es):
    # Match the recent-customer window. Do not suggest a first conversation after a
    # conversion, a recorded interaction, a quote or a purchase.
    start = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = db.query(Customer.id, Customer.full_legal_name, Customer.first_name, Customer.created_at).filter(
        Customer.tenant_id == tenant, Customer.status == "ACTIVE",
        Customer.created_at.between(utc(start), utc(now)))
    if requested:
        rows = rows.filter(Customer.id == requested[1])
    for model, link in ((Lead, Lead.converted_customer_id), (Quote, Quote.customer_id),
                        (Event, Event.customer_id), (Sale, Sale.customer_id)):
        rows = rows.filter(~db.query(model.id).filter(model.tenant_id == tenant, link == Customer.id).exists())
    for row in rows.order_by(Customer.created_at, Customer.id).limit(limit):
        day = utc(row.created_at).astimezone(now.tzinfo).strftime("%d/%m/%Y" if es else "%m/%d/%Y")
        yield Guidance(kind="customer", id=row.id, name=row.full_legal_name,
            title="Prepara el primer contacto" if es else "Prepare an introduction",
            evidence=("Alta sin interacciones registradas · " if es else "New profile with no logged interactions · ") + day,
            approach=("Comprueba si ya hubo contacto por otro medio. Si corresponde, pregunta qué necesita y cómo prefiere continuar."
                      if es else "Check for previous contact elsewhere. If appropriate, ask what they need and how they prefer to continue."),
            draft=_greeting(row.first_name, es) + ("¿En qué podemos ayudarte? ¿Prefieres seguir por aquí o agendar una llamada?"
                if es else "How can we help? Would you prefer to continue here or schedule a call?"))


def contact_plan(db, user, modules, question):
    # Use the same scope and order for the shortlist and a single profile.
    tenant = user.tenant_id
    queue = get_daily_queue(db, tenant_id=tenant, viewer=user, enabled_modules=modules)
    cutoff = datetime.fromisoformat(queue["generated_at"])
    now = cutoff.astimezone(get_crm_timezone())
    es = question.locale == "es"
    tasks = {}
    for group in ("due_today", "collections_due", "cooling_down", "suggestions"):
        for item in queue[group]:
            kind = item["entity_type"]
            if kind in SUPPORTED:
                tasks.setdefault(f"{kind}:{item['entity_id']}", item)
    resolve = _people(db, tenant, tasks)
    requested = (question.contact.kind, question.contact.id) if question.contact else None
    seen, cards = set(), []
    for rank in queue["priorities"]:
        task = tasks.get(rank["key"])
        if not task:
            continue
        resolved = resolve(task)
        if not resolved:
            continue
        key, name, first, quote = resolved
        if key in seen or (requested and key != requested):
            continue
        guide = _guide(task, rank["reason"], quote, now, es)
        if not guide:
            continue
        title, evidence, approach, draft = guide
        if draft:
            draft = _greeting(first, es) + draft
        cards.append(Guidance(kind=key[0], id=key[1], name=name, title=title, evidence=evidence,
                              approach=approach, draft=draft))
        seen.add(key)
        if requested or len(cards) == 5:
            break
    if len(cards) < 5 and (not requested or (not cards and requested[0] == "customer")):
        for intro in _introductions(db, tenant, now, requested, 5 - len(cards), es):
            if (intro.kind, intro.id) not in seen:
                cards.append(intro)
    if cards:
        answer = ("Prioridades de seguimiento" if es else "Follow-up priorities") + "\n" + "\n".join(
            f"{i}. {entry.name} · {entry.title}. {entry.evidence}. {entry.approach}"
            for i, entry in enumerate(cards, 1))
    else:
        answer = ("No encontré pendientes comerciales para este contacto." if requested else
                  "No encontré contactos con seguimiento comercial pendiente.") if es else (
                  "No pending sales follow-ups for this contact." if requested else "No pending sales follow-ups found.")
    return ContactPlan(items=cards, answer=answer, as_of_utc=cutoff,
                       timezone=getattr(now.tzinfo, "key", "UTC" if not now.utcoffset() else "Etc/GMT+7"),
                       source="Seguimiento comercial" if es else "Sales follow-up")
