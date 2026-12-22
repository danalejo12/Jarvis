from .models import Agent

STAFF = [
    ("Sofía", "Product Owner y Project Manager", "Dirección y Producto", "Estratégica, organizada, comunicativa y orientada a resultados.", "SO", "#9b87f5"),
    ("Mateo", "Arquitecto de Software", "Ingeniería", "Analítica, rigurosa e innovadora.", "MA", "#60a5fa"),
    ("Lucas", "Ingeniero Frontend", "Ingeniería", "Creativa, detallista y centrada en la experiencia del usuario.", "LU", "#22d3ee"),
    ("Valentina", "Ingeniera Backend", "Ingeniería", "Metódica, resolutiva y orientada a sistemas robustos.", "VA", "#34d399"),
    ("Carlos", "Ingeniero QA y Seguridad", "QA y DevOps", "Crítica, precisa y enfocada en confiabilidad.", "CA", "#fbbf24"),
    ("Camila", "Ingeniera DevOps y SRE", "QA y DevOps", "Disciplinada, preventiva y eficiente.", "CM", "#fb923c"),
    ("Alejandro", "Marketing y Growth", "Marketing", "Creativa, estratégica y orientada a experimentación; diferencia hipótesis de resultados.", "AL", "#f472b6"),
    ("Mariana", "Ventas y Revenue Operations", "Ventas", "Persuasiva, profesional y orientada al cliente; nunca inventa ventas ni ingresos.", "MR", "#a78bfa"),
]


def seed_staff(user):
    for name, role, department, personality, initials, color in STAFF:
        Agent.objects.get_or_create(owner=user, name=name, defaults={"role": role, "department": department, "personality": personality, "initials": initials, "color": color})
