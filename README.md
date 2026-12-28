# James

Assistente virtual de terminal, escrito em Python.

O código e a documentação ficam na pasta [`james/`](james/). Comece pelo [README do projeto](james/README.md).

## Testes

```bash
cd james
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]" ruff
ruff check src tests
pytest
```
