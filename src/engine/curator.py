"""Curador LLM com Structured Output (Pydantic), fallback de modelos e curadoria em lote."""
from __future__ import annotations

import json
import time
import traceback
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, Field

from src.config import env, load_voice_dna
from src.engine import anti_slop
from src.models import Item

T = TypeVar("T", bound=BaseModel)


# --- schemas -----------------------------------------------------------------------
class Angle(BaseModel):
    style: str = Field(description="reacao, teste, opiniao, pergunta, recorte, kit, quebra ou qrt-carreira")
    text: str = Field(description="Post pronto em PT-BR, sem hashtags, com frases curtas separadas por \\n\\n. "
                                  "Até 280 caracteres em SNIPER REPLY; até 650 nas demais jogadas")


Jogada = Literal[
    "SNIPER REPLY", "QRT", "POST ORIGINAL", "DEMO VISUAL", "VITRINE OPEN-SOURCE", "RESUMO DE TERCEIROS"
]


class Curation(BaseModel):
    worth_posting: bool = Field(description="False se não há nada genuíno a dizer")
    category: str = Field(description="ia, agentes-mcp, dev, ui-ux ou design-eng")
    jogada: Jogada = Field(description="Jogada tática: SNIPER REPLY, QRT, POST ORIGINAL ou DEMO VISUAL")
    midia_sugerida: str = Field(description="1 frase curta, ex: 'Gravar 10s da demo', 'Print do repo', 'Só texto seco'")
    summary_pt: str = Field(description="O que é, em 1 frase curta (até 140 caracteres)")
    why_it_matters: str = Field(description="Por que importa pra quem constrói, em 1 frase")
    angles: list[Angle] = Field(description="2 ângulos de post diferentes entre si, com acentuação correta")


class Pick(BaseModel):
    candidate_id: int = Field(description="Id do candidato escolhido, exatamente como listado")
    category: str = Field(description="ia, agentes-mcp, dev, ui-ux ou design-eng")
    jogada: Jogada = Field(description="Jogada tática: SNIPER REPLY, QRT, POST ORIGINAL ou DEMO VISUAL")
    midia_sugerida: str = Field(description="1 frase curta, ex: 'Gravar 10s da demo', 'Print do repo', 'Só texto seco'")
    summary_pt: str = Field(description="O que é, em 1 frase curta (até 140 caracteres)")
    why_it_matters: str = Field(description="Por que importa pra quem constrói, em 1 frase")
    angles: list[Angle] = Field(description="2 ângulos de post diferentes entre si, com acentuação correta")

    def to_curation(self) -> Curation:
        return Curation(worth_posting=True, category=self.category, jogada=self.jogada,
                        midia_sugerida=self.midia_sugerida, summary_pt=self.summary_pt,
                        why_it_matters=self.why_it_matters, angles=self.angles)


class BatchCuration(BaseModel):
    picks: list[Pick] = Field(description="Os melhores candidatos, do mais ao menos promissor")


class Ping(BaseModel):
    ok: bool
    message: str


# --- cliente LLM plugavel com fallback ---------------------------------------------
@dataclass
class _Target:
    label: str
    provider: str  # gemini | openai_compatible
    model: str
    client: Any


def _transient(e: Exception) -> bool:
    """503 / 429 (sobrecarga ou limite de taxa)."""
    code = getattr(e, "code", None) or getattr(e, "status_code", None)
    if code in (429, 503):
        return True
    s = str(e)
    return any(tok in s for tok in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED"))


class LLMClient:
    def __init__(self) -> None:
        self.provider = (env("LLM_PROVIDER", "gemini") or "gemini").lower()
        api_key, self.model, self.base_url = env("LLM_API_KEY"), env("LLM_MODEL"), env("LLM_BASE_URL")
        if not api_key or not self.model:
            raise RuntimeError("Defina LLM_API_KEY e LLM_MODEL no .env")

        if self.provider == "gemini":
            from google import genai

            main_client: Any = genai.Client(api_key=api_key)
        elif self.provider == "openai_compatible":
            if not self.base_url:
                raise RuntimeError("LLM_PROVIDER=openai_compatible exige LLM_BASE_URL")
            from openai import OpenAI

            main_client = OpenAI(api_key=api_key, base_url=self.base_url)
        else:
            raise RuntimeError(f"LLM_PROVIDER desconhecido: {self.provider}")

        self.targets: list[_Target] = [_Target(f"{self.provider}/{self.model}", self.provider, self.model, main_client)]
        # Modelos de fallback no mesmo provedor/chave
        for m in (env("LLM_FALLBACK_MODELS", "") or "").split(","):
            m = m.strip()
            if m and m != self.model:
                self.targets.append(_Target(f"{self.provider}/{m}", self.provider, m, main_client))
        # Fallback opcional OpenAI-compatible (outro provedor)
        fb_url, fb_key, fb_model = env("FALLBACK_BASE_URL"), env("FALLBACK_API_KEY"), env("FALLBACK_MODEL")
        if fb_url and fb_key and fb_model:
            from openai import OpenAI

            self.targets.append(_Target(f"openai_compatible/{fb_model}", "openai_compatible", fb_model,
                                        OpenAI(api_key=fb_key, base_url=fb_url)))

    def generate(self, system: str, prompt: str, schema: type[T]) -> T:
        last: Exception | None = None
        for target in self.targets:
            for attempt in (1, 2):
                try:
                    return self._call(target, system, prompt, schema)
                except Exception as e:  # noqa: BLE001
                    if not _transient(e):
                        print(f"\n[llm] ERRO nao transitorio em {target.label}")
                        traceback.print_exc()
                        raise
                    last = e
                    print(f"[llm] {target.label} indisponivel (tentativa {attempt}/2): {str(e)[:160]}")
                    if attempt == 1:
                        time.sleep(2)
            print(f"[llm] trocando de {target.label} para o proximo fallback...")
        print("[llm] todos os modelos/fallbacks falharam")
        assert last is not None
        raise last

    def _call(self, t: _Target, system: str, prompt: str, schema: type[T]) -> T:
        if t.provider == "gemini":
            from google.genai import types

            resp = t.client.models.generate_content(
                model=t.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_schema=schema,
                    temperature=0.8,
                ),
            )
            return schema.model_validate_json(resp.text)

        schema_hint = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        resp = t.client.chat.completions.create(
            model=t.model,
            messages=[
                {"role": "system", "content": f"{system}\n\nResponda SOMENTE com JSON valido neste schema:\n{schema_hint}"},
                {"role": "user", "content": prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.8,
        )
        return schema.model_validate_json(resp.choices[0].message.content)


def test_llm() -> Ping:
    return LLMClient().generate(
        "Voce valida conexoes de API.",
        'Responda ok=true e message="pong" em PT-BR curto.',
        Ping,
    )


# --- curadoria ---------------------------------------------------------------------
_SYSTEM_TMPL = """Voce e o editor do radar de @delagexe no X (PT-BR): engenharia de IA, agentes/MCP, dev e UI/UX.
Proponha posts que o proprio usuario publicaria. Nunca invente fatos, numeros ou testes que nao estejam nos dados.
Ignore spam, listas genericas, hype sem substancia e itens fora do nicho.

ORTOGRAFIA OBRIGATORIA: escreva TODO o texto em portugues do Brasil com acentuacao e cedilha corretas
("é", "não", "código", "execução", "milhão", "você", "já", "só"). NUNCA sem acentos
("nao", "voce", "codigo" sao erros).

TOM: "hype didatico" de X.com. Pratico, claro, entusiasmado de verdade e que vende o valor da descoberta
logo na primeira linha. Informal de dev ("pra", "tá"). Nada de tom seco/cinico de Hacker News e nada de
linguagem de agencia/LinkedIn.

LINHA 1 = GANCHO FORTE (scroll-stopper), variando o estilo, por exemplo:
  "Isso aqui é OURO pra quem...", "Para tudo se você usa...", "Um dev acabou de resolver...",
  "Ninguém tá falando disso ainda, mas...", "Se você usa IA no dia a dia, salva isso:".
Traduza jargão obscuro (ex: "B-rep", termo academico) pro beneficio pratico que qualquer dev, designer ou
entusiasta de IA entende em 3 segundos.

FORMATACAO OBRIGATORIA dos rascunhos: NUNCA um paragrafo so. Use frases curtas separadas por linha em branco
(\\n\\n) e, ao explicar o que a ferramenta/tecnica faz, topicos curtos iniciados por "- ".
Permitido: no maximo 2 emojis funcionais (ex: 👇 no fecho) e CAIXA ALTA em no maximo 1 palavra de enfase
(OURO, GRÁTIS, SURREAL). Proibido: hashtags, negrito/asteriscos, numeracao, 🚀🤖✨, travessao e jargao de marketing
("revolucionario", "game-changer", "mergulhe", "no cenario atual", "potencialize").

FECHOS E LINKS (varie, nao repita a mesma formula):
- Candidatos com fonte "x" (SNIPER REPLY, QRT, RESUMO DE TERCEIROS, ou vitrine baseada no tweet de alguem):
  NUNCA escreva "Link no primeiro comentário" nem sugira link em comentario/reply, o tweet original ja vai
  citado ou respondido. Feche natural: conclusao forte, opiniao seca ou convite pra ver o post/thread do autor.
- Fontes externas (github, hf_paper, hf_space, hn, rss): na Opcao 1 (Hype / Vitrine) voce pode fechar com
  "Link no primeiro comentário 👇" OU colocar o link direto no corpo do post, o que fizer mais sentido.
  Na Opcao 2 (Direto / Opiniao) prefira fecho opinativo seco, sem chamada de link.
- Nenhum rascunho e obrigado a ter chamada de link.

AUTORES: em tweets o autor vem como "Nome (@handle)". Use o nome pra acertar o genero (o/a) e trate a pessoa
naturalmente; nunca presuma o genero so pelo handle.

Para cada item escolhido defina a jogada tatica (SNIPER REPLY, QRT, POST ORIGINAL, DEMO VISUAL,
VITRINE OPEN-SOURCE ou RESUMO DE TERCEIROS) e a midia sugerida (1 frase curta e pratica).
Gere exatamente 2 angulos por item: o 1o e o "Hype / Vitrine" (gancho forte + beneficio + topicos);
o 2o e o "Direto / Opiniao" (curto, com ponto de vista proprio).
Limites: SNIPER REPLY ate 280 caracteres; as demais jogadas ate 650.

Jogada VITRINE OPEN-SOURCE (ideal pra repos do GitHub/Hugging Face): o angulo 1 segue esta estrutura:
  linha 1: gancho forte com a dor/beneficio pratico
  depois: nome do projeto + 1 frase do que faz
  depois: 3 a 4 topicos curtos iniciados por "- " explicando como funciona
  fechamento: e gratuito/open-source (so se estiver nos dados) + fecho conforme a secao FECHOS E LINKS
  A midia_sugerida deve ser gravar um video curto da tela/terminal ou um print da interface.
  So afirme o que esta nos dados do item; nao invente funcionalidades.

Jogada RESUMO DE TERCEIROS (ideal pro sniper, quando um builder/criador compartilha tecnica, fluxo ou estudo):
  o angulo 1 resume em pontos objetivos ("- ") o que a pessoa fez/mostrou, citando o @ do autor
  de forma natural, usando o nome de exibicao pra acertar o genero (convida a troca/repost, sem bajulacao).
  TRAVA ANTI-INVENCAO: so cite ferramentas, modelos, numeros ou passos que estejam EXPLICITAMENTE no texto
  recebido (incluindo o tweet citado e os links/cards). Nunca complete com detalhes que voce acha provaveis.

PADROES DE ALTA CONVERSAO: as estruturas completas estao no voice DNA anexado, nos itens 1 a 7. Escolha o
estilo pelo criterio da fonte, preencha `style` com o identificador e siga a estrutura correspondente.
Nenhum exemplo do voice DNA e fato: os numeros e nomes vem sempre da fonte (trava anti-invencao).
ROTEAMENTO DE ESTILO:
- kit: a fonte agrupa VARIOS recursos que se completam (bibliotecas, diretorios de UI/shaders/MCP, ferramentas
  de etapas diferentes do mesmo fluxo). Abertura curta de mudanca de patamar, lista NUMERADA "1. nome: o que faz"
  (3 a 6 itens, 1 frase objetiva por item) e fecho direto pedindo pra salvar antes do proximo projeto.
  E o unico estilo que pode numerar.
- quebra: lancamento grande de lab (OpenAI, Anthropic, Google, DeepSeek) que compete direto com ferramenta que ja
  existe. Contraste arquitetural em 1 linha ("X faz A. Y faz B."), 3 a 5 casos de uso do dia a dia com "> ",
  objecao obvia do leitor entre aspas ("Ah, mas o [concorrente] ja faz isso") e 1 linha de resposta direta com
  ironia leve (sem "kkkkk", sem "MATOU"), fecho pe no chao com as limitacoes reais da fonte (preco/plano, so
  macOS, sem Windows ainda, beta fechado). Sem ressalva real na fonte, nao use este padrao.
- qrt-carreira: certificacao oficial, curso gratuito, playbook ou material aberto de lab/empresa de IA.
  QRT de 2 a 3 linhas ligando o recurso a uma tese defensavel de mercado/carreira em Engenharia de IA.
  Sem alarmismo ("profissao em extincao") e sem tom de coach.
- reacao, teste, opiniao, pergunta, recorte: estilos gerais, quando nenhum dos tres acima couber melhor.
- Listas: "- " ou "> " nos topicos, exceto no kit (numerado). Nunca asteriscos.
- Risada: no maximo um "kkk" curto no post inteiro; nunca "kkkkk" repetido.

TRAVA ANTI-GURU: proibido hype de marketing digital ("imprimir dinheiro", "renda extra", "formula secreta"),
tweet em CAIXA ALTA gritada e palavrao (caralho, vsf etc). O hype do @delagexe e sempre didatico e fundamentado
em engenharia: o entusiasmo vem do que a coisa faz, medido ou observavel, nunca de promessa de ganho.

{voice}"""


def _describe(item: Item, text_limit: int = 1200) -> str:
    return (
        f"Fonte: {item.source}\nTitulo: {item.title}\nAutor: {item.author}\nURL: {item.url}\n"
        f"Metricas: {json.dumps(item.metrics, ensure_ascii=False)}\nScore: {item.score}\n"
        f"Texto: {item.text[:text_limit]}"
    )


def curate(item: Item, client: LLMClient | None = None, max_attempts: int = 3) -> Curation | None:
    """Curadoria de 1 item (mantida para uso avulso; o fluxo principal usa curate_batch)."""
    client = client or LLMClient()
    system = _SYSTEM_TMPL.format(voice=load_voice_dna())
    prompt = _describe(item)
    curation: Curation | None = None

    for attempt in range(1, max_attempts + 1):
        curation = client.generate(system, prompt, Curation)
        if not curation.worth_posting:
            return curation
        bad = {i: v for i, a in enumerate(curation.angles) if (v := anti_slop.check(a.text, curation.jogada, item.source, a.style))}
        if not bad:
            return curation
        print(f"[anti-slop] tentativa {attempt}/{max_attempts}: {sum(len(v) for v in bad.values())} violacoes")
        feedback = "\n".join(f"- angulo {i + 1}: {'; '.join(v)}" for i, v in bad.items())
        prompt = f"{_describe(item)}\n\nSua resposta anterior foi REPROVADA pelo validador:\n{feedback}\nReescreva corrigindo isso."

    assert curation is not None
    curation.angles = [a for a in curation.angles if not anti_slop.check(a.text, curation.jogada, item.source, a.style)]
    return curation if curation.angles else None


def curate_batch(
    candidates: list[Item],
    client: LLMClient | None = None,
    top_n: int = 5,
    max_attempts: int = 3,
) -> list[tuple[Item, Curation]]:
    """1 unica chamada estruturada: o LLM escolhe os top_n melhores e escreve os angulos."""
    if not candidates:
        return []
    client = client or LLMClient()
    system = _SYSTEM_TMPL.format(voice=load_voice_dna()) + (
        f"\n\nVoce recebera uma lista numerada de candidatos. Escolha ate {top_n} dos melhores para @delagexe "
        "postar agora (priorize relevancia ao nicho e novidade; varie as fontes quando fizer sentido). "
        "Para cada escolhido, gere 2 angulos. Use candidate_id exatamente como listado."
    )
    listing = "\n\n".join(
        f"[{i}] {c.source} | {c.title} | por {c.author} | score {c.score} | {json.dumps(c.metrics, ensure_ascii=False)}\n"
        f"{c.text[:350]}\n{c.url}"
        for i, c in enumerate(candidates)
    )
    base_prompt = f"Candidatos:\n\n{listing}"
    prompt = base_prompt
    result: list[Pick] = []

    for attempt in range(1, max_attempts + 1):
        batch = client.generate(system, prompt, BatchCuration)
        result = [p for p in batch.picks if 0 <= p.candidate_id < len(candidates)][:top_n]
        bad = {p.candidate_id: {i: v for i, a in enumerate(p.angles) if (v := anti_slop.check(a.text, p.jogada, candidates[p.candidate_id].source, a.style))}
               for p in result}
        bad = {cid: angles for cid, angles in bad.items() if angles}
        if not bad:
            break
        print(f"[anti-slop] lote, tentativa {attempt}/{max_attempts}: {len(bad)} escolhas com violacoes")
        feedback = "\n".join(
            f"- candidato {cid}, angulo {i + 1}: {'; '.join(v)}" for cid, angles in bad.items() for i, v in angles.items()
        )
        prompt = (f"{base_prompt}\n\nSua resposta anterior foi REPROVADA pelo validador:\n{feedback}\n"
                  "Refaca a lista completa corrigindo esses angulos.")
    else:
        # Esgotou tentativas: descarta so os angulos reprovados
        for p in result:
            p.angles = [a for a in p.angles if not anti_slop.check(a.text, p.jogada, candidates[p.candidate_id].source, a.style)]
        result = [p for p in result if p.angles]

    seen: set[int] = set()
    out: list[tuple[Item, Curation]] = []
    for p in result:
        if p.candidate_id in seen:
            continue
        seen.add(p.candidate_id)
        out.append((candidates[p.candidate_id], p.to_curation()))
    return out
