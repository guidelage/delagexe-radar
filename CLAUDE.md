\# Projeto: delagexe-radar (Catalisador de Posts Virais para X.com)



\## Objetivo

Construir um agente em Python 100% gratuito que atua como radar editorial e catalisador de crescimento para a conta @delagexe no X.com (PT-BR), focado em Engenharia de IA, Agentes/MCP, Desenvolvimento de Software e UI/UX (Design Engineering).



O sistema NUNCA posta automaticamente (human-in-the-loop). Ele detecta oportunidades com alta chance de tração, calcula velocidade de viralização, filtra ruído e envia alertas acionáveis no Telegram com ângulos humanizados e sem "cara de IA".



\## Stack Obrigatória (Custo Zero)

\- Linguagem: Python 3.11+

\- Coleta do X.com: `twscrape` (usando cookies `auth\_token` e `ct0` de conta secundária)

\- Coleta pré-viral: API pública do GitHub (repositórios criados nos últimos 14 dias com alta velocidade de estrelas), Hugging Face (Daily Papers + Trending Spaces), Hacker News (Firebase/Algolia API - Top e Show HN) e feeds RSS de UI/UX (Codrops, Product Hunt).

\- Banco/Memória: SQLite local (`data/radar.db`) para deduplicação, histórico de tweets/repos vistos, fila de alertas e log de feedback (preparado com camada de repositório limpa para migrar para Supabase depois).

\- LLM: Provedor plugável via OpenAI-compatible SDK ou Google GenAI SDK (configurável por `.env` para Gemini AI Studio, Groq, OpenRouter ou gateway local).

\- Entrega: Telegram Bot API (`python-telegram-bot` ou `httpx` direto) com botões inline (`Postei`, `Salvar`, `Ignorar`) quando em modo bot/webhook, ou envio limpo em MarkdownV2/HTML.



\## Arquitetura de Pastas

```text

delagexe-radar/

├── config/

│   ├── watchlist.yaml       # Perfis do X separados por tier (1 a 4)

│   ├── sources.yaml         # Feeds RSS e filtros de GitHub/HF/HN

│   └── voice\_dna.md         # Exemplos reais de cadência e regras de voz PT-BR

├── src/

│   ├── collectors/

│   │   ├── x\_sniper.py      # Coleta via twscrape com rate-limit seguro

│   │   ├── github\_vel.py    # Repos novos explodindo em estrelas (AI, MCP, UI, shaders)

│   │   ├── huggingface.py   # Daily Papers + Trending Spaces

│   │   ├── hackernews.py    # Top \& Show HN filtrados por keywords

│   │   └── rss\_ui.py        # Codrops, Product Hunt, design engineering

│   ├── engine/

│   │   ├── scoring.py       # Cálculo de Velocity Score, Ratio Hunter e Media Score

│   │   ├── dedup.py         # Deduplicação por URL/tweet\_id no SQLite

│   │   ├── curator.py       # LLM com Structured Output (Pydantic)

│   │   └── anti\_slop.py     # Validador pós-LLM que bloqueia clichês de IA

│   ├── delivery/

│   │   └── telegram.py      # Alertas imediatos (Sniper) e Briefing estruturado

│   ├── storage/

│   │   └── db.py            # SQLite schema e queries

│   └── main.py              # CLI: --mode sniper | --mode radar | --mode voice-extract

├── .env.example

├── requirements.txt

└── README.md

