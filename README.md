# delagexe-radar

Radar editorial para @delagexe (X.com, PT-BR). Detecta oportunidades, pontua velocidade, gera angulos humanizados e envia ao Telegram. Nunca posta sozinho.

## Setup (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env   # so se ainda nao existir; preencha os valores
```

## Comandos (sempre na raiz do projeto)

```powershell
python -m src.main --test-telegram
python -m src.main --test-llm
python -m src.main --mode radar --dry-run
python -m src.main --mode sniper --dry-run            # so coleta e pontua
python -m src.main --mode sniper --dry-run --curate   # tambem chama o LLM
```

`--dry-run` nao envia ao Telegram nem grava itens como vistos.
