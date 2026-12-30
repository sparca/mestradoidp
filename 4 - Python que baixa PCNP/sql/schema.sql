-- Schema SQL Server para a tabela de contratações recuperadas do PNCP (PRJ-2).
IF NOT EXISTS (
    SELECT 1 FROM sys.tables WHERE name = 'Contratacoes' AND schema_id = SCHEMA_ID('dbo')
)
BEGIN
    CREATE TABLE dbo.Contratacoes (
        numeroControlePNCP           VARCHAR(40)   NOT NULL,
        numeroCompra                 VARCHAR(50)   NULL,
        anoCompra                    INT           NULL,
        processo                     VARCHAR(50)   NULL,
        tipoInstrumentoConvocatorioId INT          NULL,
        tipoInstrumentoConvocatorioNome VARCHAR(255) NULL,
        modalidadeId                 INT           NULL,
        modalidadeNome                VARCHAR(255) NULL,
        modoDisputaId                 INT           NULL,
        modoDisputaNome               VARCHAR(255) NULL,
        situacaoCompraId              INT           NULL,
        situacaoCompraNome            VARCHAR(255) NULL,
        objetoCompra                  VARCHAR(5120) NULL,
        informacaoComplementar        VARCHAR(5120) NULL,
        srp                           BIT           NULL,
        amparoLegalCodigo             INT           NULL,
        amparoLegalNome               VARCHAR(255) NULL,
        amparoLegalDescricao          VARCHAR(MAX)  NULL,
        valorTotalEstimado            DECIMAL(18,4) NULL,
        valorTotalHomologado          DECIMAL(18,4) NULL,
        dataAberturaProposta          DATETIME2     NULL,
        dataEncerramentoProposta      DATETIME2     NULL,
        dataPublicacaoPncp            DATETIME2     NULL,
        dataInclusao                  DATETIME2     NULL,
        dataAtualizacao                DATETIME2    NULL,
        sequencialCompra               INT          NULL,
        orgaoEntidadeCnpj               VARCHAR(14)  NULL,
        orgaoEntidadeRazaoSocial         VARCHAR(255) NULL,
        orgaoEntidadePoderId              CHAR(1)    NULL,
        orgaoEntidadeEsferaId              CHAR(1)   NULL,
        unidadeOrgaoCodigo                 VARCHAR(50) NULL,
        unidadeOrgaoNome                     VARCHAR(255) NULL,
        unidadeOrgaoCodigoIbge                 INT    NULL,
        unidadeOrgaoMunicipioNome                VARCHAR(255) NULL,
        unidadeOrgaoUfSigla                        VARCHAR(2) NULL,
        unidadeOrgaoUfNome                           VARCHAR(50) NULL,
        usuarioNome                                    VARCHAR(255) NULL,
        linkSistemaOrigem                                VARCHAR(500) NULL,
        justificativaPresencial                            VARCHAR(MAX) NULL,
        dataGravacao                                         DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_Contratacoes PRIMARY KEY (numeroControlePNCP)
    );
END

-- Schema SQL Server para a tabela de itens das contratações recuperadas do PNCP (PRJ-6).
IF NOT EXISTS (
    SELECT 1 FROM sys.tables WHERE name = 'ContratacoesItens' AND schema_id = SCHEMA_ID('dbo')
)
BEGIN
    CREATE TABLE dbo.ContratacoesItens (
        numeroControlePNCP           VARCHAR(40)   NOT NULL,
        numeroItem                   INT           NOT NULL,
        descricao                    VARCHAR(5120) NULL,
        materialOuServico            CHAR(1)       NULL,
        materialOuServicoNome        VARCHAR(50)   NULL,
        valorUnitarioEstimado        DECIMAL(18,4) NULL,
        valorTotal                   DECIMAL(18,4) NULL,
        quantidade                   DECIMAL(18,4) NULL,
        unidadeMedida                VARCHAR(100)  NULL,
        orcamentoSigiloso            BIT           NULL,
        itemCategoriaId               INT          NULL,
        itemCategoriaNome             VARCHAR(255) NULL,
        criterioJulgamentoId          INT          NULL,
        criterioJulgamentoNome        VARCHAR(255) NULL,
        situacaoCompraItem            INT          NULL,
        situacaoCompraItemNome        VARCHAR(255) NULL,
        tipoBeneficio                 INT          NULL,
        tipoBeneficioNome             VARCHAR(255) NULL,
        incentivoProdutivoBasico      BIT          NULL,
        dataInclusao                  DATETIME2    NULL,
        dataAtualizacao                DATETIME2   NULL,
        temResultado                   BIT         NULL,
        informacaoComplementar          VARCHAR(5120) NULL,
        dataGravacao                      DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_ContratacoesItens PRIMARY KEY (numeroControlePNCP, numeroItem),
        CONSTRAINT FK_ContratacoesItens_Contratacoes FOREIGN KEY (numeroControlePNCP)
            REFERENCES dbo.Contratacoes (numeroControlePNCP)
    );
END
