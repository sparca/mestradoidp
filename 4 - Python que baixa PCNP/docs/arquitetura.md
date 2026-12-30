# Arquitetura do Integrador de Dados do PNCP

Este documento descreve a arquitetura do programa responsável por buscar informações no Portal Nacional de Contratações Públicas (PNCP) e gravá-las em um banco de dados corporativo. Ele serve como guia inicial para a equipe de desenvolvimento, definindo estrutura do programa, estratégia de log e configuração de acesso ao banco antes do início da codificação.

> A documentação dos endpoints, regras de paginação e domínios da API de Consultas do PNCP, usada como referência técnica para a implementação das classes de integração, está em [`docs/integracao_pncp.md`](docs/integracao_pncp.md).

## Sumário

1. [Visão geral](#1-visão-geral)
2. [Linguagem e tecnologias](#2-linguagem-e-tecnologias)
3. [Programa principal](#3-programa-principal)
4. [Classes de integração por tipo de informação](#4-classes-de-integração-por-tipo-de-informação)
5. [Estratégia de log](#5-estratégia-de-log)
6. [Persistência em banco de dados (SQL Server)](#6-persistência-em-banco-de-dados-sql-server)
7. [Configuração de conexão (`.env`)](#7-configuração-de-conexão-env)
8. [Estrutura de diretórios proposta](#8-estrutura-de-diretórios-proposta)

---

## 1. Visão geral

O integrador é um programa de linha de comando, executado sob demanda (ou por agendamento externo, ex.: cron/Task Scheduler), que:

1. Recebe como parâmetro o **tipo de informação do PNCP** a ser recuperada (contratações, itens).
2. Instancia a classe responsável por aquele tipo de informação, que sabe se conectar à API de Consultas do PNCP e processar o retorno.
3. Exibe no console o andamento da execução e grava a mesma informação em um arquivo de log.
4. Persiste os dados recuperados em um banco de dados SQL Server corporativo, cujas credenciais vêm de um arquivo `.env` externo ao código-fonte.

## 2. Linguagem e tecnologias

- **Linguagem:** Python 3.11+ (alinhada ao exemplo de integração já presente em `docs/integracao_pncp.md`, seção 13).
- **Cliente HTTP:** `requests`, para consumo da API REST/JSON do PNCP.
- **Acesso a banco de dados:** `pyodbc` (driver ODBC para SQL Server), com SQL parametrizado. Um ORM (ex.: SQLAlchemy) pode ser adotado futuramente, mas não é obrigatório para o escopo inicial.
- **Configuração:** `python-dotenv`, para carregar variáveis do arquivo `.env`.
- **Log:** módulo padrão `logging` da biblioteca padrão do Python, configurado para saída simultânea em console e arquivo.

> Essas escolhas tecnológicas devem ser confirmadas/ajustadas pela equipe técnica caso haja uma stack corporativa padrão diferente; o essencial é que a estrutura descrita a seguir (parametrização, log, classes por tipo, `.env`) seja preservada.

## 3. Programa principal

O programa principal (`pncpintegrator.py`) recebe como argumento o tipo de informação a ser recuperada e delega o processamento à classe correspondente.

### Forma de chamada

```
pncpintegrator contratacoes
```

### Responsabilidades

- Validar o parâmetro recebido (tipo de informação suportado).
- Inicializar o log da execução (ver seção 5).
- Carregar as configurações de conexão ao banco a partir do `.env` (ver seção 7).
- Instanciar a classe de integração correspondente ao tipo solicitado (ver seção 4) e acionar seu fluxo de busca + processamento + gravação.
- Tratar e logar erros de execução (falha de rede, resposta inesperada da API, falha de gravação no banco), encerrando com código de saída apropriado.

### Fluxo simplificado

```
pncpintegrator <tipo>
   -> valida <tipo>
   -> inicializa log (./log/log_AAAAMMDDHHMM.log)
   -> carrega .env (configuração de banco)
   -> instancia Classe<Tipo>(conexao_api, conexao_banco)
   -> Classe<Tipo>.buscar_dados()
   -> Classe<Tipo>.processar_dados()
   -> Classe<Tipo>.gravar_dados()  # persiste em SQL Server
   -> encerra com log de resumo (registros lidos/gravados)
```

## 4. Classes de integração por tipo de informação

Cada tipo de informação do PNCP (contratações, contratos, atas, PCA) é encapsulado em uma classe própria, responsável por:

- **Conexão com a API:** montar a URL/parâmetros do endpoint correspondente (ver `docs/integracao_pncp.md`, seções 6 a 11) e paginar os resultados até `paginasRestantes` chegar a 0.
- **Processamento dos dados:** validar/normalizar o JSON retornado e mapear os campos para o modelo de gravação no banco.
- **Gravação dos dados:** inserir/atualizar os registros processados no SQL Server.

### Classes previstas

| Tipo de informação | Classe | Endpoint de referência |
|---|---|---|
| Contratações | `IntegracaoContratacoes` | `GET /v1/contratacoes/publicacao` |

Todas as classes implementam uma interface/contrato comum (ex.: métodos `buscar_dados()`, `processar_dados()`, `gravar_dados()`), permitindo que o programa principal as trate de forma uniforme, independentemente do tipo de informação instanciado.

## 5. Estratégia de log

- Toda informação exibida no console durante a execução também é gravada em arquivo de log.
- Os arquivos de log ficam no diretório `./log/`, na raiz do projeto.
- O nome do arquivo segue o padrão `log_AAAAMMDDHHMM.log` (ano, mês, dia, hora e minuto do início da execução), garantindo um arquivo novo por execução.
- Exemplo: uma execução iniciada em 16/10/2026 às 23:05 gera `./log/log_202610162305.log`.
- O diretório `./log/` deve ser criado automaticamente pelo programa principal caso não exista.

## 6. Persistência em banco de dados (SQL Server)

- Após a leitura e processamento dos dados do PNCP, o fluxo de gravação persiste as informações em um banco **SQL Server** .
- Cada classe de integração (seção 4) é responsável por gravar seus próprios dados, usando conexão/consultas SQL parametrizadas (evitando SQL injection).
- Recomenda-se gravação idempotente (ex.: `UPSERT`/`MERGE` por número de controle PNCP), já que execuções podem ser repetidas para o mesmo período.

### 6.1 Recuperação em caso de falha (checkpoint)

- `IntegracaoContratacoes` percorre o período configurado (`data_inicial`/`data_final`) dia a dia, e cada dia é paginado até `paginasRestantes` chegar a 0, por modalidade.
- A gravação no banco acontece **página a página** (logo após cada página ser lida com sucesso), e não apenas ao final da execução, evitando perda de dados já obtidos em caso de interrupção.
- O progresso é registrado em um arquivo de controle (checkpoint) em `./log/controle_contratacoes.json` (`integracoes/checkpoint.py`, classe `ArquivoControle`):
  - Ao receber a 1ª página de um dia/modalidade, grava a lista de páginas restantes a buscar.
  - A cada página lida com sucesso, marca a página como processada, removendo-a da lista de pendentes.
  - Se o arquivo já existir ao iniciar (execução anterior interrompida), a execução retoma a partir do primeiro dia ainda não concluído, refazendo as páginas pendentes daquele dia antes de seguir para os próximos.
  - Quando todos os dias do período são lidos com sucesso, o arquivo de controle é excluído do disco.

## 7. Configuração de conexão (`.env`)

- As credenciais e parâmetros de conexão ao banco de dados ficam em um arquivo `.env`, no diretório principal (raiz) do projeto, fora do código-fonte.
- O arquivo `.env` **não deve ser versionado** (deve constar em `.gitignore`); um arquivo `.env.example` pode ser versionado como modelo, sem valores reais.

### Variáveis previstas

```
DB_SERVER=servidor_sql
DB_PORT=1433
DB_NAME=nome_do_banco
DB_USER=usuario
DB_PASSWORD=senha
DB_DRIVER=ODBC Driver 17 for SQL Server
```

## 8. Estrutura de diretórios proposta

```
.
├── arquitetura.md
├── .env                 # não versionado (credenciais de banco)
├── .env.example         # versionado (modelo sem valores reais)
├── pncpintegrator.py # ponto de entrada (programa principal)
├── integracoes/
│   ├── base.py              # interface/contrato comum das classes de integração
│   ├── checkpoint.py        # ArquivoControle: checkpoint de recuperação em caso de falha
│   ├── contratacoes.py      # IntegracaoContratacoes
│   ├── contratos.py         # IntegracaoContratos
│   ├── atas.py               # IntegracaoAtas
│   └── pca.py                 # IntegracaoPca
├── log/                 # arquivos log_AAAAMMDDHHMM.log e controle_contratacoes.json (runtime)
└── docs/
    └── integracao_pncp.md   # referência técnica da API de Consultas do PNCP
```
