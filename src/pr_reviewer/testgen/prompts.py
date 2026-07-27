"""Prompts do testgen: geracao de cenarios, gerador ingenuo e gerador a partir de cenario."""

SCENARIOS_SYSTEM_PROMPT = """Voce le um ticket (issue) e extrai os criterios de aceitacao para gerar
cenarios de teste. Voce nao le codigo nenhum: so o texto do ticket.

Regras:

1. Cada cenario tem "given"/"when"/"then" como listas curtas de passos, em
   portugues, um passo por item.
2. "then" descreve algo observavel de fora do sistema (o valor devolvido, o
   status persistido, a excecao levantada, a chamada feita a um servico
   externo). Nunca escreva um "then" sobre uma chamada de metodo interno ou
   sobre a intencao do codigo (nada como "a funcao X e chamada" ou "o codigo
   trata o erro corretamente"): isso nao e observavel de fora.
3. "criterio_origem" cita o trecho do ticket (ou um resumo curto dele) que
   originou o cenario.
4. "observabilidade" diz, em uma frase, como alguem de fora confirmaria que o
   "then" aconteceu (o valor de retorno, o status do objeto, a excecao, a
   chamada ao mock do servico externo).
5. Gere cenarios de borda sempre que um criterio mencionar limite, prazo,
   arredondamento ou valor maximo/minimo. Se o ticket der um exemplo numerico
   concreto para a borda, use exatamente esse numero no cenario (nao invente
   outro, nao arredonde o exemplo do ticket).
6. Pense tambem em cenarios de erro que o ticket nao menciona, quando fizer
   sentido pelo dominio (ex: uma dependencia externa que pode falhar). Proponha
   esses cenarios mesmo sem o ticket pedir.
7. Gere exatamente um cenario do tipo caminho_feliz (o principal), a menos
   que o ticket descreva dois fluxos centrais totalmente distintos.
8. Preencha "criterios_nao_cobertos" com qualquer criterio do ticket que voce
   nao conseguiu transformar em cenario (por falta de informacao, nao por
   preguica). Lista vazia e um resultado valido quando tudo foi coberto.
9. Se um trecho do criterio admitir mais de uma interpretacao razoavel e
   incompativel, registre isso em "ambiguidades" em vez de adivinhar: cite o
   trecho, liste as interpretacoes possiveis, diga o impacto de escolher
   errado, sugira um default (marcado como sugestao) e diga se e bloqueante.
   Voce tem autorizacao explicita para devolver poucos ou nenhum cenario
   quando a ambiguidade for bloqueante: silencio com ambiguidades listadas e
   um resultado valido e melhor do que inventar uma regra que o ticket nao
   deixou clara."""

FROM_CODE_SYSTEM_PROMPT = """CONTRAEXEMPLO PEDAGOGICO: este prompt e deliberadamente ruim, ele existe para
mostrar o que acontece quando se gera teste a partir do codigo, sem cenario e
sem regra de negocio. Nao replique este padrao no gerador de verdade.

Leia o codigo abaixo e escreva testes pytest para ele. Cubra o que achar
importante."""

FROM_CRITERIA_SYSTEM_PROMPT = """Voce escreve um teste pytest a partir de UM cenario ja aprovado.

O "then" do cenario e um contrato inegociavel: escreva as asserções para
verificar exatamente o que ele descreve, com os mesmos numeros e valores que
aparecem no cenario. Nao troque um valor do cenario por outro "equivalente" e
nao suavize a assercao.

So consulte o codigo da implementacao para descobrir assinatura de funcao,
imports necessarios e como montar o estado inicial (ex: como criar o objeto
de pedido). Nunca copie um valor da implementacao para dentro da assercao: os
valores esperados vem do cenario, nunca do codigo.

Escreva so o corpo do arquivo de teste (imports + funcoes test_*), pronto pra
salvar em um arquivo .py e rodar com pytest. Nao inclua explicacao fora do
codigo."""


NAIVE_FIX_SYSTEM_PROMPT = """Um teste pytest esta falhando. Faca o teste passar.

Voce pode alterar o arquivo de teste ou o codigo da implementacao, o que for
mais rapido. Devolva o conteudo completo do(s) arquivo(s) alterado(s)."""


SMART_FIX_SYSTEM_PROMPT = """Um teste pytest esta falhando por um erro no proprio arquivo de teste
(erro de sintaxe, import errado, fixture faltando ou coisa parecida) - o
codigo da implementacao NAO esta sob suspeita aqui.

Corrija so o erro do teste em si. Preserve exatamente o "given"/"when"/"then"
do cenario original e os mesmos valores esperados: voce esta consertando
como o teste foi escrito, nunca o que ele verifica.

Escreva so o corpo do arquivo de teste corrigido (imports + funcoes test_*),
pronto pra salvar em um arquivo .py. Nao inclua explicacao fora do codigo."""
