# Integrador de dados do PNCP

Programa de linha de comando que busca informações no Portal Nacional de
Contratações Públicas (PNCP) e as grava em um banco de dados SQL Server
corporativo. Arquitetura e referência da API em [`docs/arquitetura.md`](arquitetura.md)

## Uso

```bash
pip install -r requirements.txt
cp .env.example .env   # preencha as credenciais do banco
python pncp_integrator.py contratacoes --data-inicial 20230801 --data-final 20230802 --modalidades 6,8

# Itens de contratação: varredura de todas as contratações gravadas sem itens
python pncp_integrator.py itens

# Itens de contratação: sob demanda, para uma contratação específica
python pncp_integrator.py itens --numero-controle-pncp 01612612000106-1-000001/2024

# Anexos (documentos) de contratação: varredura de todas as contratações gravadas
python pncp_integrator.py anexos

# Anexos de contratação: sob demanda, para uma contratação específica
python pncp_integrator.py anexos --numero-controle-pncp 01612612000106-1-000001/2024
```

- Cria as tabelas `dbo.Contratacoes` e `dbo.ContratacoesItens` com o script
  [`sql/schema.sql`](sql/schema.sql) antes da primeira execução.
- Logs de cada execução ficam em `./log/log_AAAAMMDDHHMM.log` (também exibidos no console).
- O período de busca e as modalidades de contratação são informados na chamada do
  programa, por meio dos parâmetros `--data-inicial AAAAMMDD`, `--data-final AAAAMMDD`
  e `--modalidades` (códigos separados por vírgula, de 1 a 13). É necessário informar
  pelo menos um desses parâmetros para o tipo `contratacoes`; caso contrário, o
  programa exibe a ajuda e não executa. Quando `--data-inicial`/`--data-final` são
  omitidos, consulta o dia anterior à execução; quando `--modalidades` é omitido,
  percorre todas as modalidades conhecidas.
- Para o tipo `itens`, o parâmetro `--numero-controle-pncp` é opcional: quando
  informado, busca e grava apenas os itens dessa contratação; quando omitido,
  percorre todas as contratações já gravadas em `dbo.Contratacoes` que ainda não
  têm itens correspondentes, registrando em log e seguindo adiante em caso de
  falha pontual em alguma delas.
- Para o tipo `anexos`, o parâmetro `--numero-controle-pncp` também é opcional:
  quando informado, baixa apenas os anexos dessa contratação; quando omitido,
  percorre todas as contratações já gravadas em `dbo.Contratacoes`. Os anexos são
  gravados em disco, um subdiretório por contratação (nomeado com o
  `numeroControlePNCP`), dentro do diretório raiz configurado em
  `DIRETORIO_ANEXOS_CONTRATACOES` (`.env`). Contratações sem anexos publicados não
  geram diretório, e falha ao baixar um anexo específico é registrada em log sem
  interromper os demais anexos/contratações.

## Testes

```bash
pip install -r requirements.txt -r requirements-dev.txt
```