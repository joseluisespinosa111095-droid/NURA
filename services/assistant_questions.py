"""Route supported questions locally without sending data to an external model."""
import re
import unicodedata

# Match the whole request after common greetings. A condition such as
# "que compraron ayer" must never silently turn into an unfiltered count.
_PREFIX_ES = re.compile(
    r"^(?:(?:hola|oye|nura|buenos dias|buenas(?: tardes| noches)?|por favor|"
    r"me puedes decir|me podrias decir|podrias decirme|puedes decirme|me dices|dime|quiero saber|sabes) )+"
)
_PREFIX_EN = re.compile(r"^(?:(?:hello|hi|hey|nura|please|can you tell me|tell me|do you know) )+")
_COUNT_ES = re.compile(
    r"(?:cuantos clientes|(?:cual es |dame |muestrame )?(?:el |la )?"
    r"(?:total|cantidad|numero)(?: total)? de clientes)"
)
_COUNT_EN = re.compile(r"(?:how many (?:customers|clients)|(?:total )?(?:customer|client) count)")
_TOTAL_ES = re.compile(
    r"(?: registrados)?(?: tenemos| tengo| hay| tiene mi empresa)?(?: registrados)?"
    r"(?: en total)?(?: en (?:nura|mi negocio|mi empresa|el directorio|el sistema|el crm|la empresa|mi cuenta))?"
    r"(?: en total| actualmente| al dia de hoy)?"
)
_TOTAL_EN = re.compile(
    r"(?: (?:do we have|do i have|are there|are registered))?"
    r"(?: in (?:total|nura|the directory|the crm))?(?: right now)?"
)


_HELP_ES = re.compile(
    r"(?:en que(?: otras cosas| mas)? (?:me |nos )?puedes ayudar(?:me|nos)?|"
    r"que(?: mas)? (?:puedes|sabes) hacer(?: por mi)?|como (?:me |nos )?puedes ayudar(?:me|nos)?|"
    r"que (?:te puedo preguntar|puedo preguntarte)|que funciones tienes|ayuda|hola(?: nura)?|buen[oa]s? dias)"
)
_HELP_EN = re.compile(
    r"(?:what(?: else)? can you (?:do(?: for me)?|help(?: me)? with)|"
    r"how can you help(?: me)?|what can i ask you|help|hello|hi|hey)"
)


def help_text(locale: str, owner_insights: bool, modules) -> str:
    """Only advertise local business questions for an eligible owner."""
    if locale == "es":
        lines = ["Puedo ayudarte a redactar mensajes, preparar citas y planear seguimientos."]
        if "COMMERCE" in modules:
            lines.append("Prueba con «Redacta un mensaje para dar seguimiento a una cotización».")
        if owner_insights:
            lines.append("Para consultar tu directorio, pregunta «¿Cuántos clientes tenemos?». "
                         "En Mi negocio puedes revisar ventas, cobros, cotizaciones aceptadas sin venta "
                         "y clientes recientes.")
        lines.append("Solo puedo orientarte y consultar datos autorizados. No modifico registros.")
    else:
        lines = ["I can help you write messages, prepare for appointments and plan follow-ups."]
        if "COMMERCE" in modules:
            lines.append("Try asking “Draft a follow-up message about a quote.”")
        if owner_insights:
            lines.append("Ask “How many customers do we have?” to check the directory. "
                         "My business shows sales, receipts, accepted quotes without a sale and recent customers.")
        lines.append("I can offer guidance and read authorized data. I cannot edit records.")
    return "\n\n".join(lines)


def local_question(message: str) -> tuple[str, str] | None:
    normalized = unicodedata.normalize("NFKD", message.casefold())
    text = " ".join(re.findall(r"\w+", "".join(c for c in normalized if not unicodedata.combining(c))))
    es = _PREFIX_ES.sub("", text).removesuffix(" por favor").removesuffix(" porfa")
    if es in {"dame un resumen de clientes recientes", "resumen de clientes recientes"}:
        return "recent_customers", "es"
    if _HELP_ES.fullmatch(es) or _HELP_ES.fullmatch(text):
        return "help", "es"
    if match := _COUNT_ES.match(es):
        suffix = es[match.end():]
        if _TOTAL_ES.fullmatch(suffix):
            return "total_customers", "es"
        if re.fullmatch(r"(?: nuevos| recientes)?(?: tengo| tenemos| hay| se registraron)?"
                        r" en los ultimos (?:7|siete) dias| recientes", suffix):
            return "recent_customers", "es"
        return "clarify", "es"
    en = _PREFIX_EN.sub("", text).removesuffix(" please")
    if en == "give me a summary of recent customers":
        return "recent_customers", "en"
    if _HELP_EN.fullmatch(en):
        return "help", "en"
    if match := _COUNT_EN.match(en):
        suffix = en[match.end():]
        if _TOTAL_EN.fullmatch(suffix):
            return "total_customers", "en"
        if re.fullmatch(r"(?: were added| registered)? in the last (?:7|seven) days", suffix):
            return "recent_customers", "en"
        return "clarify", "en"
    return None
