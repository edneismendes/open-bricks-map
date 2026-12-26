# Contribuindo / Contributing

Obrigado por ajudar o OPEN BRICKS MAP! / Thanks for helping!

## Fluxo de branches / Branch flow

- `main`: versões estáveis / stable releases.
- `develop`: integração do trabalho em andamento / integration branch.
- Crie sua branch a partir de `develop` (`feature/...`, `fix/...`) e abra o PR **para `develop`**.
  Periodicamente `develop` é mesclada em `main` com uma tag de versão.

## Ambiente / Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[local,dev]"
ruff check . && ruff format --check . && pytest
```

O mesmo conjunto do CI roda localmente com `./scripts/ci.sh` (ou `--fast` sem Spark). Use-o antes
de cada push, e cole a saída no PR quando o GitHub Actions estiver indisponível. Para rodar
automaticamente: `pip install pre-commit && pre-commit install --hook-type pre-push`.

Testes que sobem Spark local têm o marcador `spark` (`pytest -m spark` ou `pytest -m "not spark"`).
Testes do editor que usam PostGIS têm o marcador `postgis` e só rodam com `OBM_TEST_PG_DSN`
(veja [docs/editor.md](docs/editor.md)). A App em `app/` tem testes em `tests/test_app.py` (extra
`app`); o frontend é compilado com `cd app && npm install && npm run build`.

## Regras / Guidelines

- Lógica pura (tags OSM, geração de SQL) fica fora do Spark e tem testes unitários.
- SQL gerado deve ser idempotente (`IF NOT EXISTS`) e usar identificadores validados.
- Nunca inclua dados pessoais, credenciais ou dados sensíveis (ex.: dados de pacientes).
- Dados externos precisam de licença compatível; registre fonte e licença no PR.
- Commits e PRs podem ser em português ou inglês.

## Código de conduta / Code of conduct

Seguimos o [Contributor Covenant 2.1](https://www.contributor-covenant.org/version/2/1/code_of_conduct/).
Relate problemas pelos canais em [SECURITY.md](SECURITY.md).
