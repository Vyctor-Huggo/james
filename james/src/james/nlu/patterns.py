"""Blocos de regex reutilizados pelas skills. Todos assumem texto já normalizado (fold)."""

ART = r"(?:(?:o|a|os|as|um|uma|the|an|my|meu|minha)\s+)?"
PREP_WITH = r"(?:no|na|em|com|in|with|using|usando|on)"
NAMED = r"(?:chamad[ao]|com\s+o\s+nome|com\s+nome|named|called)"
INTO = r"(?:dentro\s+d[aeo]s?|para|em|na|no|into|inside|in|to)"

V_OPEN = r"(?:abr(?:a|e|ir|i)|inici(?:e|a|ar)|execut(?:e|a|ar)|lanc(?:e|a|ar)|open|launch|start|run)"
V_CREATE = r"(?:cri(?:e|a|ar)|faca|fazer|nov[oa]|make|create|new)"
V_MOVE = r"(?:coloque|colocar|ponha|por|mova|mover|move|put|place)"
V_SEARCH = r"(?:pesquis(?:e|a|ar)|busque|busca|buscar|procur(?:e|a|ar)|search(?:\s+for)?|google|look\s+up)"
V_COPY = r"(?:copi(?:e|a|ar)|copy)"

# prefixo opcional de perguntas: "qual a", "quanto de", "how much", "mostre o"...
PQ = (
    r"(?:(?:qual\s+(?:e\s+)?|quanto\s+(?:de\s+)?|how\s+much\s+|what.?s\s+|what\s+is\s+|"
    r"show\s+(?:me\s+)?|mostre\s+)?(?:(?:o|a|os|as|the|my|meu|minha)\s+)?)"
)
