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
                         "y clientes recientes. Prueba «¿A quién doy seguimiento hoy?», «¿Qué tengo pendiente hoy?», «¿Cómo vamos este mes?» o «¿Qué me recomiendas?».")
        lines.append("Solo puedo orientarte y consultar datos autorizados. No modifico registros.")
    else:
        lines = ["I can help you write messages, prepare for appointments and plan follow-ups."]
        if "COMMERCE" in modules:
            lines.append("Try asking “Draft a follow-up message about a quote.”")
        if owner_insights:
            lines.append("Ask “How many customers do we have?” to check the directory. "
                         "My business shows sales, receipts, accepted quotes without a sale and recent customers. Try “Who should I follow up with today?”, “What are my priorities today?”, “How are we doing this month?” or “What do you recommend?”")
        lines.append("I can offer guidance and read authorized data. I cannot edit records.")
    return "\n\n".join(lines)


def local_question(message: str, topic: str | None = None) -> tuple[str, str] | None:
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
    return commercial_question(es, en, topic)


# Whole-message matches prevent applying an unrequested filter or inventing a period.
# A follow-up carries only an allowlisted subject. Resolve all numbers from the current session.
def commercial_question(es, en, topic):
    for locale, value in (("es", es), ("en", en)):
        spanish = locale == "es"
        value = value.removeprefix("y " if spanish else "and ")
        def matches(spanish_pattern, english_pattern):
            return re.fullmatch(spanish_pattern if spanish else english_pattern, value)

        if matches(r"(?:(?:a quien(?:es)?|a que clientes?) (?:le |les )?(?:doy|damos|"
                   r"(?:(?:debo|deberia|conviene|puedo|me recomiendas|tengo que) )?(?:dar|contactar|llamar|escribir|priorizar))"
                   r"(?: seguimiento)?|que clientes? (?:necesitan?|requieren?|tienen?) seguimiento|"
                   r"(?:dame )?recomendaciones (?:por cliente|comerciales personalizadas)|clientes prioritarios)"
                   r"(?: para hoy| hoy| primero)?",
                   r"(?:(?:who|which (?:customers|clients)) (?:should|can) (?:i|we) (?:contact|call|follow up with|prioritize)|"
                   r"which (?:customers|clients) need follow up|priority contacts)(?: today| first)?"):
            return "contact_plan", locale
        if matches(r".*\b(?:recomendacion(?:es)? (?:para (?:mi |el |la )?cliente|por cliente)|"
                   r"(?:como |que )(?:me recomiendas (?:hacer )?con|hago con|abordo a|le doy seguimiento a)|"
                   r"a quien(?:es)? (?:le |les )?(?:doy|debo dar) seguimiento|que clientes necesitan seguimiento)\b.*",
                   r".*\b(?:how (?:do|should) i follow up with|who should i follow up with|which customers need follow up)\b.*"):
            return "clarify_contact", locale
        if matches(r"(?:(?:dame |muestrame |quiero )?(?:mi |un |el )?resumen(?: ejecutivo)? (?:diario|de hoy|del dia)|"
                   r"que (?:tengo|tenemos|hay)(?: que hacer| pendientes?)?(?: para)? hoy|"
                   r"(?:(?:cuales son|dame|muestrame) )?(?:(?:mis|nuestras|las) )?(?:(?:tres|3) )?"
                   r"prioridades(?: de hoy| para hoy| del dia| hoy)?|por donde (?:empiezo|empezamos) hoy)",
                   r"(?:(?:show me |give me )?(?:my |a )?(?:daily (?:summary|briefing|brief)|today s (?:summary|priorities))|"
                   r"what (?:are (?:my|our) (?:top )?(?:three |3 )?priorities|do (?:i|we) have to do)(?: today)?)"):
            return "daily_brief", locale
        if matches(r"(?:como (?:nos va|vamos|va (?:mi|el) negocio|estamos)|"
                   r"(?:dame |muestrame )?(?:un |el )?resumen(?: comercial| ejecutivo| de mi negocio)?)(?: este mes| del mes)?",
                   r"(?:how (?:are we|is my business) doing|(?:show me )?(?:a )?(?:business |monthly )?summary)(?: this month)?"):
            return "overview", locale
        if matches(r"(?:(?:que (?:me |nos )?recomiendas|que (?:debo|puedo|podemos|deberiamos) hacer|"
                   r"que (?:debo |deberia )?priorizar)(?: hacer)?(?: hoy)?(?: para (?:vender mas|mejorar las ventas|mi negocio))?"
                   r"|(?:dame )?(?:una )?recomendacion(?: comercial)?|siguiente paso)",
                   r"(?:what (?:do you recommend|should (?:i|we) (?:do|prioritize))(?: next| today)?|next steps?)"):
            return "next_steps", locale
        if matches(r"(?:el |en el )?mes (?:pasado|anterior)|hoy|este mes|comparalo(?: con el mes pasado)?",
                   r"(?:last|this) month|today|compare (?:it|that)(?: to last month)?"):
            if topic not in ("sales", "receipts"):
                return "clarify_metric", locale
            when = ("today" if value in ("hoy", "today") else "compare" if value.startswith(("compar", "this", "este"))
                    else "previous")
            return when + "_" + topic, locale
        if matches(r"(?:cuanto (?:dinero )?(?:nos |me )?(?:queda |falta |tengo |tenemos |esta |hay )?"
                   r"(?:pendiente (?:de )?|por )?cobrar(?: de (?:lo vendido|las ventas) este mes)?|"
                   r"cuanto (?:nos |me )?deben(?: los clientes)?|(?:cuanto (?:hay |esta )?)?(?:saldo |saldos )?(?:vencidos?|pendientes?|por cobrar)|"
                   r"cuanto (?:tengo|tenemos|hay) pendiente(?: de cobro)?|cuentas por cobrar)",
                   r"(?:how much (?:is (?:still )?(?:outstanding|overdue)|(?:am i|are we) owed)|outstanding balances?|receivables)"):
            return "balances", locale
        if matches(r"(?:(?:que|cuales son los) (?:productos|servicios|productos o servicios|conceptos) "
                   r"(?:se (?:venden|vendieron) mas|vendimos mas|vendi mas|mas vendidos)|que (?:se vende|se vendio|vendi|vendimos) mas|"
                   r"(?:mis )?(?:productos|servicios) mas vendidos|ventas por (?:producto|servicio))(?: este mes| del mes)?",
                   r"(?:top (?:products|services|items)|what (?:sold|sells) (?:best|the most)|best selling products)(?: this month)?"):
            return "products", locale
        if matches(r"(?:(?:como (?:va|vamos con|esta|le fue a) (?:mi |el )?equipo)|"
                   r"(?:ventas|productividad|actividad|desempeno|rendimiento) (?:por (?:empleado|vendedor|persona)|del equipo|de mi equipo)|"
                   r"quien (?:vendio mas|registro mas ventas))(?: este mes)?",
                   r"(?:team (?:performance|activity)|sales by employee|who sold the most)(?: this month)?"):
            return "team", locale
        if matches(r"(?:que |cuales )?cotizaciones aceptadas (?:siguen sin venta|no tienen venta|estan pendientes)",
                   r"(?:which )?accepted quotes (?:still have no sale|without sales?)"):
            return "accepted_unconverted", locale
        if matches(r"(?:(?:cual es |como va )?(?:mi |la |nuestra )?(?:tasa de )?conversion(?: de cotizaciones)?|"
                   r"cuantas cotizaciones(?: se hicieron| hice| hicimos| se crearon| tenemos| se cerraron| convertimos|"
                   r" cerramos| se convirtieron en (?:ventas?|una venta))?(?: y cuantas (?:se cerraron|cerramos|se convirtieron en ventas?))?)"
                   r"(?: este mes| del mes)?",
                   r"(?:quote conversion(?: rate)?|how many quotes (?:did we (?:create|close)|converted|were accepted))(?: this month)?"):
            return "conversion", locale
        sales = (r"(?:cuanto (?:he |hemos )?(?:vendido|vendi|vendimos|vendemos)|cuantas ventas (?:hice|hicimos|tengo|tenemos)|"
                 r"(?:como (?:van|estan) |compara |comparar |muestrame |dame )?(?:las |mis |nuestras )?ventas|"
                 r"(?:cual (?:es|fue) )?(?:mi |el )?ticket promedio|(?:por que )?(?:(?:estoy|estamos) vendiendo|vendimos|vendi) (?:menos|mas)|"
                 r"por que (?:bajaron|subieron) (?:mis |las )?ventas)")
        receipts = r"(?:cuanto (?:he |hemos )?(?:cobrado|cobre|cobramos)|(?:como van |compara )?(?:mis |los )?cobros)"
        for name, pattern, english in (("sales", sales, r"(?:how much did (?:i|we) sell|(?:compare )?(?:our )?sales|average (?:sale|ticket))"),
                                       ("receipts", receipts, r"(?:how much did (?:i|we) collect|(?:compare )?receipts)")):
            m = matches(pattern + r"( hoy| el mes (?:anterior|pasado)| este mes| del mes)?"
                        r"( (?:comparado con|contra|vs|frente a|y|con) el mes (?:pasado|anterior))?",
                        english + r"( today| last month| this month)?( (?:vs|compared (?:to|with)|to) last month)?")
            if m:
                period, comparison = m.groups()
                if period in (" hoy", " today"):
                    return ("clarify_metric" if comparison else "today_" + name), locale
                if period in (" el mes pasado", " el mes anterior", " last month") and not comparison:
                    return "previous_" + name, locale
                return "compare_" + name, locale
        if matches(r"(?:cuanto (?:vend|cobr)|cuantas (?:ventas|cotizaciones)|ventas (?:en|de|por)|"
                   r"mis ventas|por que (?:vend|bajaron)|como vamos |cuanto (?:me|nos) deben|que productos se vend|"
                   r"cuanto tengo pendiente|cobros (?:de|en)|que me recomiendas hacer para vender).*",
                   r"(?:how much did (?:i|we) (?:sell|collect)|how many quotes |sales (?:in|for|by) ).*"):
            return "clarify_metric", locale
    # Extra free text (e.g. a named customer or a custom period) is not a provider prompt.
    if re.search(r"\b(?:que (?:me |nos )?recomiendas|recomiendame|recomendaciones? comerciales?|"
                 r"recomendacion comercial|que (?:debo|deberia) priorizar|cuanto (?:hemos |he )?"
                 r"(?:vendido|vendimos|vendi|cobre|cobramos|cobrado)|ventas (?:de|por)|"
                 r"saldos? (?:pendientes?|vencidos?))\b", es):
        return "clarify_metric", "es"
    if re.search(r"\b(?:what (?:do you|would you) recommend|business recommendations?|"
                 r"how much did (?:we|i) (?:sell|collect))\b", en):
        return "clarify_metric", "en"
    return None
