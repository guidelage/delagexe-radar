"""Validador pos-LLM: bloqueia cliches roboticos de IA/agencia/LinkedIn.

Tom alvo: "hype didatico" de X.com. Liberado: ate 2 emojis funcionais (ex: 👇),
1 palavra em CAIXA ALTA de enfase, listas curtas com "-", ">" ou "•".
Trava anti-guru: sem "imprimir dinheiro", sem gritaria em CAIXA ALTA e sem palavrao.
Lista numerada continua proibida, exceto no padrao "kit bookmarkavel" (style=kit).
Risada: no maximo uma ocorrencia curta de "kkk" por texto.
"""
from __future__ import annotations

import re

SHORT_MAX_CHARS = 280  # SNIPER REPLY
LONG_MAX_CHARS = 650  # QRT, POST ORIGINAL, DEMO VISUAL, VITRINE, RESUMO
SHORT_FORMATS = {"SNIPER REPLY"}
MAX_EMOJIS = 2
MAX_CAPS_WORDS = 1
MAX_LAUGHS = 1
MAX_LAUGH_CHARS = 4  # "kkkk" no maximo; "kkkkk" ja e exagero

# Unicos estilos que podem usar lista numerada ("1. nome: o que faz").
NUMBERED_STYLES = ("kit", "bookmark")

_RULES: list[tuple[str, str]] = [
    (r"\bmergulh\w+", "verbo 'mergulhar'"),
    (r"no mundo (atual|de hoje|da tecnologia)", "abertura de palestra"),
    (r"na era d[aeo]", "abertura de palestra"),
    (r"voc[eê] sabia que", "gancho de coach"),
    (r"vamos (explorar|desvendar|descobrir|entender)", "tom de aula"),
    (r"\b(desbloque\w+|desvend\w+|potencializ\w+|alavanc\w+)", "verbo de marketing"),
    (r"revolucion\w+", "superlativo vazio"),
    (r"game[- ]?changer", "cliche"),
    (r"\b(disruptiv\w+|incr[ií]vel|surpreendente|impressionante|fascinante)", "adjetivo vazio"),
    (r"\bem resumo\b|\bem suma\b|\bem conclus[aã]o\b", "fechamento de redacao"),
    (r"[eé] importante (ressaltar|destacar|notar|lembrar)", "enchimento"),
    (r"\bvale (a pena )?ressaltar", "enchimento"),
    (r"\b(next level|jornada|ecossistema robusto|cen[aá]rio atual|panorama)\b", "cliche"),
    (r"o que (voc[eê]s?|vcs?) acha(m)?\??\s*$", "engagement bait"),
    (r"\b(?:me\s+)?(?:siga|segue)\s+(?:para|pra)\s+mais\b", "CTA genérico de perfil agregador"),
    (r"\bthread\b|🧵", "thread bait"),
    (r"\*\*|__", "negrito robótico"),
    (r"#\w+", "hashtag"),
    (r"[🚀🤖✨💡🔥🧠⚡🎯💥🙌🎉🤯]", "emoji de IA"),
    (r"—|–", "travessao longo"),
    (r"\bn[aã]o [eé] (apenas |s[oó] )?[^.\n]{1,40}[,;]? (mas|e) (sim )?[eé]\b", "estrutura 'nao e X, e Y'"),
    (r"\bn[aã]o [eé] (apenas |s[oó] )?[^.\n]{1,40}[,;]\s*(é|eh)\b", "estrutura 'nao e X, e Y'"),
    (r"\bmais do que (apenas |s[oó] )?(uma?|o)\b", "estrutura 'mais do que'"),
    # Trava anti-guru: hype de marketing digital e palavrao. O hype do @delagexe e didatico e de engenharia.
    (r"imprim\w+ dinheiro|dinheiro (f[aá]cil|no piloto autom)|renda (extra|passiva)|ficar (rico|milion[aá]rio)"
     r"|liberdade financeira|f[oó]rmula secreta|ningu[eé]m te conta", "hype de guru/marketing digital"),
    (r"\b(caralh\w*|carai|vsf|vtnc|pqp|krl|porra|foda-se|puta que (o )?pariu|fdp)\b", "palavrão"),
]
_COMPILED = [(re.compile(p, re.IGNORECASE), why) for p, why in _RULES]

_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
_CAPS = re.compile(r"\b[A-ZÁÀÂÃÉÊÍÓÔÕÚÇ]{4,}\b")
_ACRONYMS = {"HTML", "JSON", "YAML", "REST", "WEBGL", "WEBGPU", "NVIDIA", "OPENAI", "NODE", "DENO", "LLMS"}

# Listas curtas com "-" ou "> " sao sempre permitidas. Asterisco nunca.
# Numeracao ("1. nome: o que faz") so passa no estilo "kit".
_ASTERISK_BULLET = re.compile(r"(?m)^\s*\*\s")
_NUMBERED_LIST = re.compile(r"(?m)^\s*\d+[\).]\s")

# Risada: no maximo uma ocorrencia e curta ("kkk"/"kkkk"); "kkkkk" ja e exagero.
_LAUGH = re.compile(r"\bk{3,}\b", re.IGNORECASE)


# Mencao a "link no primeiro comentario/reply" (proibida em tweets do X; opcional nas fontes externas)
LINK_COMMENT_RE = re.compile(
    r"primeiro coment|1[ºo°] coment|link (no|nos|nas|na) (coment|resposta|reply|replies)|link (vai )?(no|na) reply"
    r"|link (vai )?(aqui )?(embaixo|abaixo) ?(nos? coment)",
    re.IGNORECASE,
)


def max_chars_for(jogada: str | None) -> int:
    return SHORT_MAX_CHARS if jogada in SHORT_FORMATS else LONG_MAX_CHARS


def allows_numbering(style: str | None) -> bool:
    """So o padrao "kit bookmarkavel" pode numerar a lista."""
    s = (style or "").lower()
    return any(tok in s for tok in NUMBERED_STYLES)


def check(text: str, jogada: str | None = None, source: str | None = None,
          style: str | None = None) -> list[str]:
    """Retorna lista de violacoes (vazia = texto aprovado).

    Nenhum texto e reprovado por NAO ter "link no primeiro comentario"; so se ele aparecer em tweets do X.
    """
    problems: list[str] = []
    if source == "x" and LINK_COMMENT_RE.search(text):
        problems.append("menciona link no comentário, mas o tweet original já está citado/respondido")
    limit = max_chars_for(jogada)
    if len(text) > limit:
        problems.append(f"{len(text)} caracteres (máximo {limit})")

    for pattern, why in _COMPILED:
        m = pattern.search(text)
        if m:
            problems.append(f"{why}: '{m.group(0).strip()}'")

    if not allows_numbering(style):
        m = _NUMBERED_LIST.search(text)
        if m:
            problems.append(f"lista numerada/markdown de IA: '{m.group(0).strip()}'")

    m = _ASTERISK_BULLET.search(text)
    if m:
        problems.append(f"lista com asterisco: '{m.group(0).strip()}'")

    laughs = _LAUGH.findall(text)
    if len(laughs) > MAX_LAUGHS or (laughs and len(laughs[0]) > MAX_LAUGH_CHARS):
        problems.append(f"risada repetida ou longa: '{max(laughs, key=len)}'; use no máximo um 'kkk' curto")

    emojis = _EMOJI.findall(text)
    if len(emojis) > MAX_EMOJIS:
        problems.append(f"{len(emojis)} emojis (máximo {MAX_EMOJIS})")

    caps = [w for w in _CAPS.findall(text) if w not in _ACRONYMS]
    if len(caps) > MAX_CAPS_WORDS:
        problems.append(f"CAIXA ALTA em {len(caps)} palavras ({', '.join(caps)}); use em no máximo 1")

    # Gritaria: tweet (quase) todo em CAIXA ALTA
    letters = [c for c in text if c.isalpha()]
    if len(letters) >= 20 and sum(c.isupper() for c in letters) / len(letters) > 0.4:
        problems.append("gritaria em CAIXA ALTA; o hype é didático, não grito")

    # Formatacao: nada de paredao de texto (reply curto fica isento)
    if limit > SHORT_MAX_CHARS:
        lines = [l for l in text.split("\n") if l.strip()]
        if len(text) > 200 and len(lines) < 3:
            problems.append("paredão de texto: use frases curtas com quebra de linha (\\n\\n) e tópicos com '-'")
        elif any(len(l) > 220 for l in lines):
            problems.append("linha muito longa (mais de 220 caracteres); quebre em frases curtas")
    return problems
