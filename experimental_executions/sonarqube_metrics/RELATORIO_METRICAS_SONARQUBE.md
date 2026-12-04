# Métricas de Qualidade de Código — SonarQube

APIs geradas pelo TDDAgents (`tdd_agents_generated_code`): **API Validador de CPF** e **API de Cadastro de Usuários**.

- **Gerado em:** 2026-11-25 09:45:14
- **SonarQube:** Community Build 26.11.0.134175 (local, Docker, perfil de qualidade padrão *Sonar way* para TypeScript)
- **Scanner:** `sonarsource/sonar-scanner-cli` (Docker), analisador SonarJS (TypeScript)
- **Testes/cobertura:** Vitest do próprio projeto, cobertura V8 exportada em LCOV
- **Código gerado não modificado:** cada projeto foi copiado para um diretório temporário e analisado lá; o SHA-256 de `src/` + `tests/` do original foi conferido antes e depois (ver `*/raw/source_integrity.txt`).

## 1. Resumo

Limiares e operadores do script de referência, com as decisões registradas em 1.3. As métricas **por função** (complexidades, tamanho e parâmetros) usam o maior valor entre as funções, medido pelo SonarQube (ver 1.1 e 1.2). As demais são medidas de **projeto** retornadas pela API do SonarQube (`/api/measures/component`). Ratings usam a escala do Sonar, de A (melhor) a E.

| Métrica | Meta | API Validador de CPF — valor | API Validador de CPF — status | API de Cadastro de Usuários — valor | API de Cadastro de Usuários — status |
|---|---|---|---|---|---|
| **Métricas originais** | | | | | |
| Complexidade Cognitiva (máxima por função) | ≤ 15 | 6 | ✅ PASSED | 5 | ✅ PASSED |
| Complexidade Ciclomática (máxima por função) | ≤ 10 | 10 | ✅ PASSED | 9 | ✅ PASSED |
| Densidade de Code Smells (por 100 LOC) | ≤ 5 | 0,33 | ✅ PASSED | 0,11 | ✅ PASSED |
| Duplicação de Código | ≤ 3% | 0% | ✅ PASSED | 0% | ✅ PASSED |
| Cobertura de Testes | ≥ 90% | 98,20% | ✅ PASSED | 96,10% | ✅ PASSED |
| Debt Ratio | ≤ 5% | 0% | ✅ PASSED | 0,10% | ✅ PASSED |
| Porcentagem de Testes Unitários (sucesso) | ≥ 100% | 100% | ✅ PASSED | 100% | ✅ PASSED |
| **Métricas adicionadas** | | | | | |
| Cobertura de Branches | ≥ 90% | 96,50% | ✅ PASSED | 93,60% | ✅ PASSED |
| Tamanho de Função (máx. linhas por função) | ≤ 200 | 35 | ✅ PASSED | 55 | ✅ PASSED |
| Parâmetros por Função (máximo) | ≤ 7 | 5 | ✅ PASSED | 3 | ✅ PASSED |
| Rating de Manutenibilidade | = A | A | ✅ PASSED | A | ✅ PASSED |
| Rating de Confiabilidade | = A | A | ✅ PASSED | A | ✅ PASSED |
| Rating de Segurança | = A | A | ✅ PASSED | A | ✅ PASSED |
| Rating de Revisão de Segurança | = A | A | ✅ PASSED | A | ✅ PASSED |
| Bugs | = 0 | 0 | ✅ PASSED | 0 | ✅ PASSED |
| Vulnerabilidades | = 0 | 0 | ✅ PASSED | 0 | ✅ PASSED |
| Security Hotspots | = 0 | 0 | ✅ PASSED | 0 | ✅ PASSED |
| **Status geral** | |  | **✅ PASSED** |  | **✅ PASSED** |

### 1.1 Métricas por função: complexidade, tamanho e parâmetros

**Decisão (2026-11-25):** os limites de complexidade (cognitiva ≤ 15, ciclomática ≤ 10) valem para **cada função**, que é como o SonarQube os define (regras `typescript:S3776` e `typescript:S1541`). O script de referência original comparava a **soma** do projeto (`cognitive_complexity` e `complexity`), que cresce com o tamanho do código. Por esse critério antigo, as duas APIs reprovariam (somas na tabela abaixo, apenas como informação).

Tamanho e parâmetros por função usam os limites padrão das regras do Sonar: `typescript:S138` (≤ 200 linhas por função) e `typescript:S107` (≤ 7 parâmetros).

Como medir por função: o SonarQube só publica medidas agregadas por arquivo e projeto. Para obter o valor de cada função, o mesmo código foi analisado num projeto auxiliar (`<chave>-complexity-probe`) cujo perfil de qualidade contém só as regras S3776, S1541, S138 e S107, todas com limiar 0. Assim o Sonar registra uma issue com o valor medido para cada função. O projeto oficial continua com o perfil *Sonar way*, então code smells, dívida técnica e debt ratio não são afetados. A regra S107 também se aplica a **assinaturas de tipo** de função (por exemplo `cb: (x: number) => void`), que não são funções implementadas. Essas ocorrências foram descartadas.

| Indicador | API Validador de CPF | API de Cadastro de Usuários |
|---|---|---|
| Funções (medida `functions` / funções medidas no projeto auxiliar) | 47 / 47 | 91 / 91 |
| Complexidade Cognitiva — soma do projeto (informativo) | 47 | 106 |
| Complexidade Cognitiva — média por função (Sonar) | 1 | 1,16 |
| Complexidade Cognitiva — **máxima por função** | 6 | 5 |
| Funções com Complexidade Cognitiva > 15 | 0 | 0 |
| Complexidade Ciclomática — soma do projeto (informativo) | 97 | 207 |
| Complexidade Ciclomática — média por função (Sonar) | 2,06 | 2,27 |
| Complexidade Ciclomática — **máxima por função** | 10 | 9 |
| Funções com Complexidade Ciclomática > 10 | 0 | 0 |
| Complexidade Cognitiva — soma das funções (projeto auxiliar) | 45 | 95 |
| Complexidade Ciclomática — soma das funções (projeto auxiliar) | 96 | 204 |
| Tamanho da função — média (linhas) | 8,77 | 8,08 |
| Tamanho da função — **máximo (linhas)** | 35 | 55 |
| Funções com mais de 200 linhas | 0 | 0 |
| Parâmetros por função — média | 1,43 | 1,08 |
| Parâmetros por função — **máximo** | 5 | 3 |
| Funções com mais de 7 parâmetros | 0 | 0 |
| Critério: todas as funções dentro dos 4 limites | ✅ PASSED | ✅ PASSED |

A soma por função difere um pouco do total do projeto. O total agregado do Sonar inclui código fora de funções (nível de módulo), e as regras por função (S1541/S3776) não contabilizam exatamente da mesma forma as funções aninhadas. A diferença é pequena e não muda nenhum veredito.

### 1.2 Distribuição por função

Quantidade de funções por faixa de valor.

| Métrica | Faixa | API Validador de CPF | API de Cadastro de Usuários |
|---|---|---|---|
| Complexidade Cognitiva | 0 | 25 | 50 |
| Complexidade Cognitiva | 1–5 | 21 | 41 |
| Complexidade Cognitiva | 6–10 | 1 | 0 |
| Complexidade Cognitiva | 11–15 | 0 | 0 |
| Complexidade Cognitiva | ≥ 16 | 0 | 0 |
| Complexidade Ciclomática | 1 | 24 | 49 |
| Complexidade Ciclomática | 2–5 | 21 | 33 |
| Complexidade Ciclomática | 6–10 | 2 | 9 |
| Complexidade Ciclomática | ≥ 11 | 0 | 0 |
| Tamanho da função (linhas) | 1–10 | 30 | 66 |
| Tamanho da função (linhas) | 11–30 | 15 | 24 |
| Tamanho da função (linhas) | 31–50 | 2 | 0 |
| Tamanho da função (linhas) | 51–200 | 0 | 1 |
| Tamanho da função (linhas) | ≥ 201 | 0 | 0 |
| Parâmetros por função | 0 | 5 | 24 |
| Parâmetros por função | 1–2 | 36 | 61 |
| Parâmetros por função | 3–4 | 5 | 6 |
| Parâmetros por função | 5–7 | 1 | 0 |
| Parâmetros por função | ≥ 8 | 0 | 0 |

### 1.3 Decisões do responsável (2026-11-25)

| Decisão | Detalhe |
|---|---|
| Complexidade por função | Limites 15 (cognitiva) e 10 (ciclomática) aplicados ao maior valor entre as funções. A soma do projeto é só informativa. |
| Cobertura ≥ 90% | Vale para todas as metas de cobertura: cobertura geral (antes ≥ 80%) e cobertura de branches. |
| Ratings = A | Manutenibilidade, confiabilidade, segurança e revisão de segurança. |
| Bugs, vulnerabilidades e hotspots = 0 | Os três precisam ser zero. |
| Tamanho e parâmetros por função | Padrões do Sonar: ≤ 200 linhas (S138) e ≤ 7 parâmetros (S107), maior valor entre as funções. |
| Densidade de comentários | Excluída do relatório. |

## 2. API Validador de CPF

- **Projeto Sonar:** `tddagents-api-cpf` · análise `aea734b6-21db-468e-b9ad-29aca375e6a3` em 2026-11-25T12:44:23+0000
- **Código analisado:** `tdd_agents_generated_code/API_VALIDADOR_DE_CPF/project` (`sonar.sources=src`, `sonar.tests=tests`)
- **Integridade do original:** src+tests SHA256 (inalterado antes/depois da análise): 384c55324d2ef773340a04a845101e6edba3a02304a14de1db68a901f1911a7d
- **Quality Gate (Sonar way):** OK

### Métricas gerais

| Medida | Valor |
|---|---|
| Linhas de código úteis (NCLOC) | 608 |
| Linhas totais / arquivos / funções | 716 / 14 / 47 |
| Code smells | 2 |
| Densidade de code smells (code_smells / NCLOC × 100) | 0,33 |
| Bugs / Vulnerabilidades / Security hotspots | 0 / 0 / 0 |
| Security hotspots revisados | não se aplica (nenhum hotspot) |
| Dívida técnica (sqale_index) | 4 min |
| Debt ratio (Sonar, 1 casa decimal) | 0% |
| Debt ratio sem arredondamento (sqale_index ÷ (NCLOC × 30 min) × 100) | 0,022% |
| Ratings (manutenibilidade / confiabilidade / segurança / revisão de segurança) | A / A / A / A |
| Cobertura total / de linhas / de branches | 98,20% / 98,70% / 96,50% |
| Linhas a cobrir / não cobertas | 521 / 7 |
| Condições a cobrir / não cobertas | 144 / 5 |
| Duplicação (densidade / linhas / blocos) | 0% / 0 / 0 |
| Testes (total / falhas / erros / ignorados) | 707 / 0 / 0 / 0 |
| Sucesso dos testes (test_success_density) | 100% |
| Tempo de execução dos testes | 2,83 s |

### Issues abertas no SonarQube

| Tipo | Severidade | Regra | Local | Mensagem | Esforço |
|---|---|---|---|---|---|
| CODE_SMELL | MINOR | `typescript:S7773` | `src/config/env.ts:43` | Prefer `Number.NaN` over `NaN`. | 2min |
| CODE_SMELL | MINOR | `typescript:S7773` | `src/config/env.ts:45` | Prefer `Number.NaN` over `NaN`. | 2min |

### Métricas por arquivo (`src/`)

| Arquivo | NCLOC | Funções | Ciclomática | Cognitiva | Cobertura | Code smells | Duplicação |
|---|---|---|---|---|---|---|---|
| `src/app.ts` | 32 | 2 | 4 | 0 | 100% | 0 | 0% |
| `src/config/env.ts` | 55 | 5 | 14 | 9 | 100% | 2 | 0% |
| `src/controllers/cpfController.ts` | 30 | 2 | 3 | 1 | 100% | 0 | 0% |
| `src/infrastructure/errorHandlers.ts` | 54 | 8 | 20 | 10 | 95,10% | 0 | 0% |
| `src/infrastructure/errors.ts` | 54 | 1 | 2 | 1 | 100% | 0 | 0% |
| `src/infrastructure/jsonParser.ts` | 17 | 2 | 3 | 2 | 100% | 0 | 0% |
| `src/infrastructure/logger.ts` | 4 | 1 | 1 | 0 | 100% | 0 | 0% |
| `src/infrastructure/swagger.ts` | 36 | 3 | 5 | 3 | 100% | 0 | 0% |
| `src/routes/cpfRoutes.ts` | 29 | 7 | 9 | 2 | 100% | 0 | 0% |
| `src/routes/docsRoutes.ts` | 7 | 2 | 2 | 0 | 100% | 0 | 0% |
| `src/schemas/cpfDocs.ts` | 151 | 3 | 3 | 0 | 100% | 0 | 0% |
| `src/schemas/cpfSchemas.ts` | 25 | 2 | 11 | 6 | 100% | 0 | 0% |
| `src/server.ts` | 42 | 6 | 9 | 6 | 85,20% | 0 | 0% |
| `src/services/cpfService.ts` | 72 | 3 | 11 | 7 | 100% | 0 | 0% |

### Funções mais complexas (top 10 por complexidade cognitiva)

| Função | Local | Cognitiva (≤ 15) | Ciclomática (≤ 10) | Linhas (≤ 200) | Parâmetros (≤ 7) |
|---|---|---|---|---|---|
| `classificarCorpo` | `src/schemas/cpfSchemas.ts:21` | 6 | 10 | 13 | 1 |
| `codigoDoErro` | `src/infrastructure/errorHandlers.ts:6` | 5 | 7 | 8 | 1 |
| `parsePort` | `src/config/env.ts:40` | 4 | 5 | 11 | 2 |
| `validarCpf` | `src/services/cpfService.ts:44` | 3 | 5 | 35 | 1 |
| `main` | `src/server.ts:32` | 3 | 2 | 14 | 3 |
| `parseEnum` | `src/config/env.ts:17` | 2 | 3 | 13 | 0 |
| `parseHost` | `src/config/env.ts:31` | 2 | 3 | 8 | 2 |
| `<anônima em app.setErrorHandler(...)>` | `src/infrastructure/errorHandlers.ts:21` | 2 | 3 | 8 | 3 |
| `<anônima em instancia.addHook(...)>` | `src/infrastructure/swagger.ts:25` | 2 | 3 | 8 | 3 |
| `normalizar` | `src/services/cpfService.ts:29` | 2 | 3 | 5 | 1 |

### Maiores funções (top 5 por linhas)

| Função | Local | Cognitiva (≤ 15) | Ciclomática (≤ 10) | Linhas (≤ 200) | Parâmetros (≤ 7) |
|---|---|---|---|---|---|
| `validarCpf` | `src/services/cpfService.ts:44` | 3 | 5 | 35 | 1 |
| `registrarSwagger` | `src/infrastructure/swagger.ts:9` | 0 | 1 | 31 | 1 |
| `criarCpfController` | `src/controllers/cpfController.ts:14` | 0 | 1 | 19 | 1 |
| `<anônima em app.register(...)>` | `src/infrastructure/swagger.ts:24` | 0 | 1 | 18 | 1 |
| `validarCpf` | `src/controllers/cpfController.ts:15` | 1 | 2 | 17 | 0 |

### Funções com mais parâmetros (top 5)

| Função | Local | Cognitiva (≤ 15) | Ciclomática (≤ 10) | Linhas (≤ 200) | Parâmetros (≤ 7) |
|---|---|---|---|---|---|
| `exemplo200` | `src/schemas/cpfDocs.ts:81` | 0 | 1 | 12 | 5 |
| `<função anônima, linha 8>` | `src/infrastructure/jsonParser.ts:8` | 2 | 2 | 14 | 3 |
| `main` | `src/server.ts:32` | 3 | 2 | 14 | 3 |
| `<anônima em app.setErrorHandler(...)>` | `src/infrastructure/errorHandlers.ts:21` | 2 | 3 | 8 | 3 |
| `frameworkErrors` | `src/infrastructure/errorHandlers.ts:40` | 1 | 2 | 8 | 3 |

Lista completa: `CPF/functions_complexity.json`.

## 3. API de Cadastro de Usuários

- **Projeto Sonar:** `tddagents-api-cadastro` · análise `7d9797d6-7697-4b4a-91c5-bb4cd1f64df8` em 2026-11-25T12:45:45+0000
- **Código analisado:** `tdd_agents_generated_code/API_CADASTRO/project` (`sonar.sources=src`, `sonar.tests=tests`)
- **Integridade do original:** src+tests SHA256 (inalterado antes/depois da análise): bf16917d51e2d0162732eed828c32cf0f5c2b2ee62b7fea2fb5ae0418e384a55
- **Quality Gate (Sonar way):** OK

### Métricas gerais

| Medida | Valor |
|---|---|
| Linhas de código úteis (NCLOC) | 920 |
| Linhas totais / arquivos / funções | 1125 / 18 / 91 |
| Code smells | 1 |
| Densidade de code smells (code_smells / NCLOC × 100) | 0,11 |
| Bugs / Vulnerabilidades / Security hotspots | 0 / 0 / 0 |
| Security hotspots revisados | não se aplica (nenhum hotspot) |
| Dívida técnica (sqale_index) | 20 min |
| Debt ratio (Sonar, 1 casa decimal) | 0,10% |
| Debt ratio sem arredondamento (sqale_index ÷ (NCLOC × 30 min) × 100) | 0,072% |
| Ratings (manutenibilidade / confiabilidade / segurança / revisão de segurança) | A / A / A / A |
| Cobertura total / de linhas / de branches | 96,10% / 97,80% / 93,60% |
| Linhas a cobrir / não cobertas | 313 / 7 |
| Condições a cobrir / não cobertas | 219 / 14 |
| Duplicação (densidade / linhas / blocos) | 0% / 0 / 0 |
| Testes (total / falhas / erros / ignorados) | 1294 / 0 / 0 / 0 |
| Sucesso dos testes (test_success_density) | 100% |
| Tempo de execução dos testes | 52,23 s |

### Issues abertas no SonarQube

| Tipo | Severidade | Regra | Local | Mensagem | Esforço |
|---|---|---|---|---|---|
| CODE_SMELL | MAJOR | `typescript:S8786` | `src/schemas/cadastroSchema.ts:36` | Simplify this regular expression to reduce its runtime, as it has super-linear performance due to backtracking. | 20min |

### Métricas por arquivo (`src/`)

| Arquivo | NCLOC | Funções | Ciclomática | Cognitiva | Cobertura | Code smells | Duplicação |
|---|---|---|---|---|---|---|---|
| `src/app.ts` | 43 | 3 | 8 | 3 | 100% | 0 | 0% |
| `src/config/env.ts` | 85 | 7 | 23 | 20 | 100% | 0 | 0% |
| `src/controllers/usuarioController.ts` | 43 | 3 | 8 | 6 | 100% | 0 | 0% |
| `src/infrastructure/database.ts` | 23 | 4 | 8 | 4 | 100% | 0 | 0% |
| `src/infrastructure/errorHandlers.ts` | 28 | 4 | 11 | 8 | 100% | 0 | 0% |
| `src/infrastructure/errors.ts` | 28 | 3 | 3 | 0 | 100% | 0 | 0% |
| `src/infrastructure/hash.ts` | 22 | 3 | 3 | 0 | 100% | 0 | 0% |
| `src/infrastructure/jsonParser.ts` | 39 | 5 | 8 | 4 | 100% | 0 | 0% |
| `src/infrastructure/logger.ts` | 14 | 1 | 2 | 1 | 100% | 0 | 0% |
| `src/infrastructure/migrate.ts` | 54 | 5 | 14 | 12 | 70,70% | 0 | 0% |
| `src/infrastructure/swagger.ts` | 22 | 1 | 1 | 0 | 100% | 0 | 0% |
| `src/infrastructure/usuarioRepository.ts` | 53 | 6 | 11 | 5 | 100% | 0 | 0% |
| `src/routes/docsRoutes.ts` | 5 | 2 | 2 | 0 | 100% | 0 | 0% |
| `src/routes/usuarioRoutes.ts` | 28 | 7 | 7 | 0 | 100% | 0 | 0% |
| `src/schemas/cadastroSchema.ts` | 148 | 19 | 67 | 32 | 100% | 1 | 0% |
| `src/schemas/openapi.ts` | 165 | 3 | 3 | 0 | 100% | 0 | 0% |
| `src/server.ts` | 73 | 12 | 22 | 10 | 85% | 0 | 0% |
| `src/services/cadastroService.ts` | 47 | 3 | 6 | 1 | 100% | 0 | 0% |

### Funções mais complexas (top 10 por complexidade cognitiva)

| Função | Local | Cognitiva (≤ 15) | Ciclomática (≤ 10) | Linhas (≤ 200) | Parâmetros (≤ 7) |
|---|---|---|---|---|---|
| `codigoDoErro` | `src/infrastructure/errorHandlers.ts:11` | 5 | 6 | 8 | 1 |
| `cadastrar` | `src/controllers/usuarioController.ts:23` | 5 | 4 | 24 | 2 |
| `validarCadastro` | `src/schemas/cadastroSchema.ts:166` | 5 | 4 | 11 | 2 |
| `validarEmail` | `src/schemas/cadastroSchema.ts:128` | 4 | 7 | 11 | 1 |
| `validarDatabaseUrl` | `src/infrastructure/migrate.ts:21` | 4 | 6 | 12 | 1 |
| `lerTexto` | `src/schemas/cadastroSchema.ts:66` | 4 | 6 | 8 | 2 |
| `diasNoMes` | `src/schemas/cadastroSchema.ts:87` | 4 | 4 | 4 | 2 |
| `validarData` | `src/schemas/cadastroSchema.ts:92` | 3 | 9 | 16 | 2 |
| `buildApp` | `src/app.ts:28` | 3 | 6 | 22 | 1 |
| `main` | `src/server.ts:61` | 3 | 6 | 25 | 1 |

### Maiores funções (top 5 por linhas)

| Função | Local | Cognitiva (≤ 15) | Ciclomática (≤ 10) | Linhas (≤ 200) | Parâmetros (≤ 7) |
|---|---|---|---|---|---|
| `loadConfig` | `src/config/env.ts:42` | 3 | 4 | 55 | 1 |
| `schemaDeErro` | `src/schemas/openapi.ts:87` | 0 | 1 | 29 | 1 |
| `createUsuarioController` | `src/controllers/usuarioController.ts:21` | 0 | 1 | 28 | 1 |
| `createUsuarioRepository` | `src/infrastructure/usuarioRepository.ts:33` | 0 | 1 | 28 | 1 |
| `createCadastroService` | `src/services/cadastroService.ts:30` | 0 | 3 | 27 | 1 |

### Funções com mais parâmetros (top 5)

| Função | Local | Cognitiva (≤ 15) | Ciclomática (≤ 10) | Linhas (≤ 200) | Parâmetros (≤ 7) |
|---|---|---|---|---|---|
| `validarCampo` | `src/schemas/cadastroSchema.ts:147` | 2 | 6 | 14 | 3 |
| `<função anônima, linha 37>` | `src/infrastructure/jsonParser.ts:37` | 2 | 2 | 12 | 3 |
| `integer` | `src/config/env.ts:67` | 3 | 4 | 7 | 3 |
| `<anônima em app.setErrorHandler(...)>` | `src/infrastructure/errorHandlers.ts:22` | 3 | 3 | 7 | 3 |
| `parseInteger` | `src/config/env.ts:22` | 3 | 5 | 5 | 3 |

Lista completa: `CADASTRO/functions_complexity.json`.

## 4. Como as métricas foram obtidas

| Métrica | Fonte no SonarQube | Cálculo |
|---|---|---|
| Complexidade Cognitiva | Regra `typescript:S3776` (limiar 0) no projeto auxiliar | Maior complexidade cognitiva entre as funções. A soma do projeto (`cognitive_complexity`) aparece só como informação |
| Complexidade Ciclomática | Regra `typescript:S1541` (limiar 0) no projeto auxiliar | Maior complexidade ciclomática (McCabe) entre as funções. A soma do projeto (`complexity`) aparece só como informação |
| Tamanho de Função | Regra `typescript:S138` (limiar 0) no projeto auxiliar | Maior número de linhas entre as funções |
| Parâmetros por Função | Regra `typescript:S107` (limiar 0) no projeto auxiliar | Maior número de parâmetros entre as funções (assinaturas de tipo descartadas) |
| Densidade de Code Smells | `code_smells`, `ncloc` | `code_smells / ncloc × 100` (code smells por 100 linhas de código úteis, igual ao script de referência) |
| Duplicação de Código | `duplicated_lines_density` | Linhas duplicadas / linhas totais × 100 |
| Cobertura de Testes | `coverage` | Combina linhas e condições cobertas, a partir do LCOV gerado pelo Vitest (V8) |
| Cobertura de Branches | `branch_coverage` | Condições cobertas / condições a cobrir × 100 |
| Debt Ratio | `sqale_debt_ratio` | Custo de correção dos code smells / custo estimado de desenvolvimento (30 min por linha) × 100 |
| Rating de Manutenibilidade | `sqale_rating` | A: debt ratio ≤ 5%; B: ≤ 10%; C: ≤ 20%; D: ≤ 50%; E: > 50% |
| Rating de Confiabilidade | `reliability_rating` | A: 0 bugs; B: pelo menos 1 bug menor; C: major; D: critical; E: blocker |
| Rating de Segurança | `security_rating` | A: 0 vulnerabilidades; B: minor; C: major; D: critical; E: blocker |
| Rating de Revisão de Segurança | `security_review_rating` | A: ≥ 80% dos hotspots revisados (ou nenhum hotspot); B: ≥ 70%; C: ≥ 50%; D: ≥ 30%; E: < 30% |
| Bugs | `bugs` | Issues de confiabilidade (tipo BUG) abertas, perfil *Sonar way* |
| Vulnerabilidades | `vulnerabilities` | Issues de segurança (tipo VULNERABILITY) abertas |
| Security Hotspots | `security_hotspots` | Trechos sensíveis que exigem revisão manual |
| Porcentagem de Testes Unitários | `test_success_density` | (testes − falhas − erros) / testes × 100, a partir do JUnit do Vitest convertido para o formato *Generic Test Execution* |

Diferenças em relação ao exemplo (projeto Python), por as APIs serem TypeScript:

- A cobertura é lida de `coverage/lcov.info` (`sonar.javascript.lcov.reportPaths`) em vez de `coverage.xml`.
- O SonarJS não importa JUnit (`sonar.python.xunit.reportPath` é exclusivo de Python). O JUnit do Vitest é convertido para o formato genérico (`sonar.testExecutionReportPaths`) por `scripts/junit_to_sonar_generic.py`.
- As complexidades são avaliadas por função, não pela soma do projeto, por decisão do responsável (ver 1.3).
- Foram adicionadas cobertura de branches, ratings, bugs, vulnerabilidades, hotspots, tamanho e parâmetros por função, e a meta de cobertura subiu para ≥ 90% (ver 1.3).
- `sonar.language=py` foi removido (o SonarQube detecta a linguagem pela extensão). A análise usa `sonar.typescript.tsconfigPaths=tsconfig.json`.
- As exclusões incluem `node_modules`, `dist`, `coverage` e diretórios do agente (`.tddagents`, `.vitest`), além de `*.txt` e `*.md`.

## Reprodução

```bash
# SonarQube local (já criado neste ambiente)
docker start sonarqube   # http://localhost:9000
source ~/.config/sonarqube-local/credentials.env && export SONAR_TOKEN
cd experimental_executions/code_quality_sonarqube_metrics
./scripts/run_sonar_analysis.sh all     # ou CPF / CADASTRO
```

O teste da API de Cadastro precisa do PostgreSQL do `docker-compose.yml` do projeto em `localhost:5432`.

## Arquivos desta pasta

| Caminho | Conteúdo |
|---|---|
| `RELATORIO_METRICAS_SONARQUBE.md` | Este relatório |
| `<API>/sonar_metrics_report.txt` | Relatório textual no formato do script de referência |
| `<API>/sonar-project.properties` | Configuração da análise |
| `<API>/metrics.json` | Todas as medidas do projeto e a avaliação das regras |
| `<API>/files_measures.json` | Medidas por arquivo |
| `<API>/issues.json` | Issues abertas |
| `<API>/functions_complexity.json` | Por função: complexidade cognitiva e ciclomática, linhas e parâmetros (SonarQube, projeto auxiliar) |
| `<API>/vitest_output.txt`, `<API>/sonar_scanner_output.txt`, `<API>/sonar_scanner_probe_output.txt` | Logs dos testes e dos scanners (oficial e auxiliar) |
| `<API>/raw/` | LCOV, JUnit, relatório genérico de testes e hash de integridade |
| `scripts/` | Scripts da análise |
