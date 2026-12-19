# Índices do Banco Central, cópia diária

Cópia diária de séries mensais públicas do Sistema Gerenciador de Séries Temporais (SGS) do Banco Central do Brasil, no mesmo formato da API do SGS. Os valores não são alterados: cada arquivo é a resposta da API, conferida e com um mês por linha.

| Arquivo | Série | Código no SGS | Desde |
|---|---|---|---|
| `sgs/433.json` | IPCA, variação mensal (%) | 433 | 2015-01 |
| `sgs/189.json` | IGP-M, variação mensal (%) | 189 | 2015-01 |
| `sgs/188.json` | INPC, variação mensal (%) | 188 | 2015-01 |
| `sgs/4390.json` | Selic acumulada no mês (%) | 4390 | 2015-01 |
| `sgs/29543.json` | Taxa legal do art. 406 do Código Civil (%) | 29543 | 2024-08 |

`sgs/ultima-coleta.json` guarda a hora (UTC) da última coleta conferida de cada série. Ela muda a cada execução boa: quem lê os arquivos sabe por ela se a cópia parou, mesmo quando os valores não mudam.

Fonte dos dados: Banco Central do Brasil, SGS (`api.bcb.gov.br`).

## Como é atualizada

- A ação `Coleta diária do SGS` (`.github/workflows/coleta.yml`) roda duas vezes por dia e também pode ser iniciada à mão, em Actions, Coleta diária do SGS, Run workflow.
- Ela pede cada série à API do SGS com o script `coletar.py`, que usa só a biblioteca padrão do Python.
- Antes de gravar, o script confere cada resposta: o formato das datas e dos valores, valores entre -50% e 50%, meses em ordem e sem repetição, nenhum mês depois do mês atual e nenhum mês que já estava guardado faltando.
- O arquivo de uma série só muda quando o Banco Central publicou um mês novo ou mudou um valor. O histórico do repositório mostra, com data, cada mudança.
- Cada pedido ao Banco Central tem até 20 tentativas, com um intervalo aleatório de 30 a 60 segundos entre elas, quando a resposta não chega, vem com erro do servidor, recusa passageira (403, 408 ou 429) ou com uma página no lugar dos dados. O registro da execução mostra cada tentativa e, quando vem uma página, o tipo e o título dela. Se um pedido esgotar as tentativas, ou se a execução passar de 35 minutos tentando, os seguintes da mesma execução têm uma tentativa só; a coleta seguinte tenta de novo.
- Se uma série falhar, o arquivo dela fica como estava e a execução termina com erro, o que gera um aviso por e-mail ao dono do repositório.

## Atualização manual

Se a coleta automática parar, um mês novo pode ser incluído à mão:

1. Abra no navegador o endereço da série, trocando o código e as datas (dia/mês/ano), por exemplo `https://api.bcb.gov.br/dados/serie/bcdata.sgs.433/dados?formato=json&dataInicial=01/10/2026&dataFinal=31/12/2026`.
2. Edite o arquivo da série aqui no GitHub e acrescente no fim as linhas que faltam, no mesmo formato e na ordem dos meses, com uma vírgula depois de cada linha, menos a última.
3. Confira cada valor duas vezes, com ponto decimal como no site (por exemplo `0.46`): um valor errado num mês já passado pode ser copiado de vez por quem lê estes arquivos.
4. Grave a mudança com uma mensagem que diga de onde vieram os valores.

Enquanto a coleta automática estiver parada, a hora da série em `sgs/ultima-coleta.json` continua antiga, e quem lê os arquivos segue avisado de que a cópia parou. A coleta seguinte confere o arquivo inteiro de novo com a resposta do Banco Central. A cópia publicada no GitHub Pages costuma mudar em segundos; duas gravações próximas podem deixá-la com a versão anterior, e a coleta pede a reconstrução quando a cópia não bate com o repositório.
