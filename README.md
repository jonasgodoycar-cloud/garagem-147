# GARAGEM 147

Sistema web para controle de serviços de **lava-car e estética automotiva**: registra carros e motos, acompanha o atendimento e fecha o caixa do dia. Roda no notebook e também abre no celular pela rede Wi-Fi local, sem internet e sem login.

![Em atendimento](docs/atendimento.png)

## Funcionalidades

- **Entrada de serviço** com todos os campos opcionais: serviços, dados do cliente e do veículo, checklist de avarias, pertences, observações e várias fotos.
- **Concluir ou cancelar** pela lista numerada, com a placa em destaque.
- **Listas** de em atendimento, concluídos e cancelados, com busca por placa e filtro por data.
- **Caixa do dia** e **encerramento do dia**, com histórico de fechamentos.
- **Backup automático** ao encerrar o dia e ao sair, mantendo os 30 mais recentes.
- Valores em reais aceitam `120,50`, `120.50` ou `1.200,50` e são guardados em centavos.

| Caixa do dia | No celular |
|---|---|
| ![Caixa](docs/caixa.png) | <img src="docs/celular.png" width="240" alt="Versão para celular"> |

## Tecnologias

Python 3.10+, Flask, SQLite e HTML/CSS/JavaScript puros, sem build e sem dependências externas além do Flask.

## Como executar

**Windows:** instale o Python e dê dois cliques em `iniciar.bat`.

**Linux/macOS:**

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Abra `http://localhost:8147`. No celular, na mesma rede Wi-Fi, use o endereço mostrado no terminal. No Firewall do Windows, libere o Python na rede **Privada**.

## Testes

```sh
python -m unittest discover -s tests
```

## Estrutura

```
app.py          servidor e rotas da API
database.py     esquema e conexões do SQLite
services.py     dinheiro, fotos e regras auxiliares
templates/      página única
static/         CSS e JavaScript
tests/          testes automatizados
```

## Dados e backup

Os dados ficam em `data/` (banco e fotos), fora do Git. Os backups ficam em `data/backups/`; use `GARAGEM_BACKUP` para apontar para outra pasta, como uma sincronizada na nuvem. Para restaurar, feche o sistema, copie o `garagem.db` do backup escolhido para `data/` e as fotos de `backups/fotos` para `data/fotos`.

## Aviso de segurança

Não há login: qualquer pessoa na mesma rede acessa o sistema. Use apenas em rede privada e não abra a porta no roteador.

## Licença

MIT, veja [LICENSE](LICENSE).
