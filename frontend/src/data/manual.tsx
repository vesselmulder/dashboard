import type { ReactNode } from 'react'

/**
 * Conteúdo do Manual do usuário, dirigido por dados (renderizado por ManualPage).
 * Escopo: usuário comum (sem funções de administrador). Duas partes: Site e Agente.
 * Manter em .tsx para permitir ReactNode (negrito, <code>) dentro dos textos.
 */

export interface FieldItem {
  rotulo: string
  descricao: ReactNode
}

export type ManualBlock =
  | { tipo: 'paragrafo'; texto: ReactNode }
  | { tipo: 'lista'; itens: ReactNode[] }
  | { tipo: 'passos'; itens: ReactNode[] }
  | { tipo: 'campos'; itens: FieldItem[] }
  | { tipo: 'nota'; titulo?: string; texto: ReactNode }

export interface ManualSection {
  id: string
  titulo: string
  resumo?: string
  blocos: ManualBlock[]
}

export interface ManualPart {
  id: string
  titulo: string
  descricao: string
  secoes: ManualSection[]
}

const parteSite: ManualPart = {
  id: 'site',
  titulo: 'Parte 1 — O Site',
  descricao:
    'Como usar o painel web do Dashboard: acompanhar seus personagens ao vivo, cadastrá-los, ' +
    'organizar farm, acompanhar bosses e eventos e ajustar suas configurações.',
  secoes: [
    {
      id: 'visao-geral',
      titulo: '1. Visão geral e acesso',
      resumo: 'O que é o sistema, como entrar e como navegar.',
      blocos: [
        {
          tipo: 'paragrafo',
          texto: (
            <>
              O <strong>Dashboard</strong> é uma ferramenta para gerir suas contas e personagens do
              servidor MEGAMU. Ele mostra, em tempo real, quem está online, em que mapa e servidor, quanto
              falta para o <em>off attack</em> e o VIP, além de guardar o cadastro dos seus personagens,
              baús, bosses e a agenda de eventos. O trabalho pesado de religar as contas é feito pelo{' '}
              <strong>agente</strong> instalado no seu computador (ver a Parte 2).
            </>
          ),
        },
        {
          tipo: 'passos',
          itens: [
            <>
              Abra o site e entre com o seu <strong>apelido</strong> e o <strong>código de acesso</strong>{' '}
              (fornecidos pelo dono). Não existe cadastro público — o acesso é criado por quem administra.
            </>,
            <>Depois de entrar, o menu à esquerda dá acesso a todas as áreas do sistema.</>,
          ],
        },
        {
          tipo: 'lista',
          itens: [
            <><strong>Dashboard</strong> — visão ao vivo dos personagens.</>,
            <><strong>Boss Log</strong> — kills e contagem de respawn dos bosses.</>,
            <><strong>Eventos</strong> — agenda do servidor com contagem regressiva.</>,
            <><strong>Personagens</strong> — cadastro de login + personagem.</>,
            <><strong>Baús</strong> — perfis de armazenamento.</>,
            <><strong>Download</strong> — baixar o agente para Windows.</>,
            <><strong>Configurações</strong> — Telegram, tipos de farm, off attack e seu código.</>,
          ],
        },
        {
          tipo: 'nota',
          titulo: 'Sair e trocar de código',
          texto: (
            <>
              Use <strong>Sair</strong> no rodapé do menu para encerrar a sessão. Para trocar o seu código
              de acesso, vá em <strong>Configurações → Alterar meu código</strong>.
            </>
          ),
        },
      ],
    },
    {
      id: 'dashboard',
      titulo: '2. Dashboard',
      resumo: 'Estado ao vivo de todos os personagens, com off attack e VIP.',
      blocos: [
        {
          tipo: 'paragrafo',
          texto: (
            <>
              É a tela principal. Ela se atualiza sozinha (tempo real) e combina o que o{' '}
              <strong>agente</strong> reporta com os dados do dashboard do MEGAMU. No topo há uma faixa de
              status e quatro números-resumo.
            </>
          ),
        },
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Faixa de status', descricao: 'Mostra se o agente está online, há quanto tempo o config foi sincronizado e há quanto tempo os dados do dashboard chegaram.' },
            { rotulo: 'Total cadastrados', descricao: 'Quantos personagens estão sincronizados no sistema.' },
            { rotulo: 'Online agora', descricao: 'Quantos estão com sinal ativo no servidor.' },
            { rotulo: 'Farm / UP', descricao: 'Quantos personagens estão em cada uma dessas categorias.' },
          ],
        },
        {
          tipo: 'paragrafo',
          texto: (
            <>
              Os personagens aparecem em seções: <strong>Farm</strong>, <strong>UP</strong>,{' '}
              <strong>SANTA</strong> e <strong>Outros</strong>. Cada linha traz as colunas abaixo. Clique em
              uma linha para abrir os detalhes e <strong>editar</strong> o personagem.
            </>
          ),
        },
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Online', descricao: 'Verde = online, vermelho = offline, — = sem informação.' },
            { rotulo: 'Servidor / Mapa / Coordenada', descricao: 'Onde o personagem está no momento.' },
            { rotulo: 'Level / Reset', descricao: 'Progresso do personagem.' },
            { rotulo: 'VIP', descricao: 'Tempo restante de VIP. Fica amarelo quando falta pouco (≤ 3 dias) e vermelho quando expira.' },
            { rotulo: 'Off Attack', descricao: 'Contagem regressiva do off attack ativo (verde → amarelo → vermelho conforme acaba), ou um status como "Caiu!", "Morreu!", "Expirado".' },
          ],
        },
        {
          tipo: 'paragrafo',
          texto: (
            <>
              Na coluna <strong>Off Attack</strong>, cada conta tem dois botões: <strong>↻ Resetar</strong>{' '}
              (reinicia o timer para o tempo cheio) e <strong>⌛ Expirar</strong> (marca como vencido — o
              agente vai relogar aquela conta). Na faixa do topo há as versões <strong>em massa</strong>:
              "Resetar todos" e "Expirar todos".
            </>
          ),
        },
        {
          tipo: 'nota',
          titulo: 'Grupos SANTA',
          texto: (
            <>
              Personagens com status <strong>SANTA</strong> podem ser organizados em grupos de até{' '}
              <strong>5</strong>. Use o seletor de grupo na própria linha; um grupo cheio aparece marcado
              como "(cheio)".
            </>
          ),
        },
      ],
    },
    {
      id: 'personagens',
      titulo: '3. Personagens',
      resumo: 'Cadastro unificado de login + personagem, organizado por classe.',
      blocos: [
        {
          tipo: 'paragrafo',
          texto: (
            <>
              Aqui você cadastra cada personagem junto com o <strong>login</strong> da conta. Os
              personagens ficam agrupados em cartões por <strong>classe</strong>; clique num cartão para ver
              a lista daquela classe. Só personagens com um <strong>status</strong> definido aparecem no
              Dashboard.
            </>
          ),
        },
        {
          tipo: 'passos',
          itens: [
            <>Clique em <strong>+ Novo personagem</strong>.</>,
            <>Preencha login, nome, classe e os demais campos.</>,
            <>Escolha o <strong>status</strong> (é ele que decide onde o personagem aparece no Dashboard).</>,
            <>Salve. Use <strong>Sincronizar MEGAMU</strong> para atualizar level/reset a partir do jogo.</>,
          ],
        },
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Login / Nome / Classe', descricao: 'Identificação da conta e do personagem dentro do jogo.' },
            { rotulo: 'Resets / Level / Master Level / Ruud', descricao: 'Progresso do personagem.' },
            { rotulo: 'Status', descricao: 'Em uso, Farm - <tipo>, UP ou SANTA. Define a seção no Dashboard.' },
            { rotulo: 'Duração offattack (h)', descricao: 'Tempo do off attack só dessa conta. Vazio = usa o padrão das Configurações.' },
            { rotulo: 'Observações', descricao: 'Anotações livres da conta e do personagem.' },
          ],
        },
        {
          tipo: 'lista',
          itens: [
            <>Use a <strong>busca</strong> (nome ou login) e o <strong>filtro por classe</strong> para achar rápido.</>,
            <>Dá para <strong>editar</strong> (clicando na linha) e <strong>excluir</strong> cada personagem.</>,
          ],
        },
        {
          tipo: 'nota',
          titulo: 'Senha e chaves ficam no agente',
          texto: (
            <>
              A <strong>senha</strong> e as chaves (key/keyM) da conta <strong>não</strong> são digitadas
              aqui. A senha fica apenas no seu computador (no agente) e as chaves vêm automaticamente do
              launcher. O site guarda só os dados do personagem.
            </>
          ),
        },
      ],
    },
    {
      id: 'baus',
      titulo: '4. Baús',
      resumo: 'Perfis simples de armazenamento vinculados a personagens.',
      blocos: [
        {
          tipo: 'paragrafo',
          texto: (
            <>
              Permite registrar um <strong>perfil de baú</strong> para um personagem já cadastrado — útil
              para saber qual personagem guarda o quê. É um registro informativo (não mexe nos itens do
              jogo).
            </>
          ),
        },
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Personagem', descricao: 'A quem o baú pertence (escolhido entre os já cadastrados).' },
            { rotulo: 'Categoria de item', descricao: 'O tipo do que fica guardado (ex.: joias, asas, consumíveis).' },
            { rotulo: 'Última movimentação', descricao: 'Quando você mexeu por último (texto livre, ex.: "Hoje, 21:15").' },
            { rotulo: 'Observações', descricao: 'Anotações livres.' },
          ],
        },
        {
          tipo: 'lista',
          itens: [
            <>Filtre a lista por <strong>categoria de item</strong>.</>,
            <>É possível <strong>editar</strong> e <strong>excluir</strong> cada perfil.</>,
          ],
        },
      ],
    },
    {
      id: 'boss-log',
      titulo: '5. Boss Log',
      resumo: 'Kills dos bosses por servidor, com contagem de respawn.',
      blocos: [
        {
          tipo: 'paragrafo',
          texto: (
            <>
              Mostra os últimos <em>kills</em> de cada boss e calcula quando ele deve nascer de novo. As
              abas no topo trocam entre os bosses; cada aba mostra "X prontos · Y servidores".
            </>
          ),
        },
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Respawn', descricao: 'Tempo de renascimento do boss selecionado. Clique em Editar para ajustar (horas e minutos). Fica salvo no seu navegador.' },
            { rotulo: 'Ordenar', descricao: 'Por countdown (mais perto de nascer primeiro), por servidor ou por kill mais recente.' },
            { rotulo: 'Status', descricao: '"Nasceu!" (pronto), "Atenção!" (falta pouco) ou "Morto!" (ainda no timer).' },
          ],
        },
        {
          tipo: 'lista',
          itens: [
            <>A tabela mostra, por servidor, a última kill, quem matou, o local e a contagem regressiva.</>,
            <>Abaixo há o <strong>histórico completo</strong> de kills do boss selecionado.</>,
            <>Os dados são atualizados automaticamente; o botão <strong>Atualizar</strong> força a atualização.</>,
          ],
        },
      ],
    },
    {
      id: 'eventos',
      titulo: '6. Eventos',
      resumo: 'Agenda do servidor com contagem regressiva.',
      blocos: [
        {
          tipo: 'paragrafo',
          texto: (
            <>
              Lista os eventos do servidor com os próximos horários e quanto falta para cada um. Os horários
              seguem o fuso do servidor (padrão UTC-3, horário de Brasília).
            </>
          ),
        },
        {
          tipo: 'lista',
          itens: [
            <>No topo, os <strong>próximos 6 eventos</strong> aparecem em destaque com o countdown.</>,
            <>Filtre por <strong>dia da semana</strong> ou use a <strong>busca</strong> por nome.</>,
            <>Ao filtrar por um dia, os horários que <strong>já passaram</strong> ficam marcados em vermelho.</>,
          ],
        },
      ],
    },
    {
      id: 'configuracoes',
      titulo: '7. Configurações',
      resumo: 'Telegram, tipos de farm, off attack padrão e troca de código.',
      blocos: [
        {
          tipo: 'paragrafo',
          texto: <>Reúne os ajustes da sua conta, em cartões.</>,
        },
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Telegram', descricao: 'Receba avisos no Telegram quando um personagem morrer ou cair. Traz um passo a passo (BotFather → token → chat ID). Use Testar e depois Salvar; e ligue o toggle "Ativar notificações".' },
            { rotulo: 'Tipos de Farm', descricao: 'Crie e remova sub-tipos de farm; eles aparecem no cadastro de personagens e no Dashboard.' },
            { rotulo: 'Duração do offattack', descricao: 'Tempo padrão (em horas) do off attack de todas as contas. Cada conta pode ter um valor próprio no cadastro.' },
            { rotulo: 'Alterar meu código', descricao: 'Troca o seu código de acesso. O código antigo deixa de funcionar (mínimo 6 caracteres).' },
          ],
        },
        {
          tipo: 'nota',
          titulo: 'Configurar o Telegram',
          texto: (
            <>
              No Telegram, fale com <strong>@BotFather</strong>, envie <code>/newbot</code> e copie o{' '}
              <strong>token</strong>. Mande uma mensagem qualquer ao seu bot, acesse{' '}
              <code>https://api.telegram.org/bot&lt;SEU_TOKEN&gt;/getUpdates</code> e copie o{' '}
              <code>chat.id</code>. Cole os dois no cartão, clique em <strong>Testar</strong> e{' '}
              <strong>Salvar</strong>.
            </>
          ),
        },
      ],
    },
    {
      id: 'download',
      titulo: '8. Download do agente',
      resumo: 'Baixar o programa que roda no seu Windows.',
      blocos: [
        {
          tipo: 'paragrafo',
          texto: (
            <>
              A página <strong>Download</strong> disponibiliza o <strong>Dashboard.exe</strong>, o agente que
              roda na sua máquina, faz o login automático e reloga as contas. Ela mostra a versão publicada
              e um resumo dos primeiros passos. O uso completo do agente está na Parte 2 deste manual.
            </>
          ),
        },
        {
          tipo: 'nota',
          titulo: 'Suas senhas ficam no seu PC',
          texto: (
            <>
              As senhas das contas são guardadas apenas na sua máquina, cifradas pelo Windows.{' '}
              <strong>Nunca</strong> são enviadas ao servidor.
            </>
          ),
        },
      ],
    },
  ],
}

const parteAgente: ManualPart = {
  id: 'agente',
  titulo: 'Parte 2 — O Agente (Dashboard.exe)',
  descricao:
    'O programa que roda no seu Windows, faz login nas contas e reloga automaticamente. Ele lê o jogo ' +
    'diretamente e segue os gatilhos definidos no site.',
  secoes: [
    {
      id: 'agente-o-que-e',
      titulo: '1. O que é e o que precisa',
      resumo: 'Requisitos e ideia geral.',
      blocos: [
        {
          tipo: 'paragrafo',
          texto: (
            <>
              O agente é um aplicativo <strong>Windows</strong>. Ele conecta ao mesmo servidor do site,
              descobre suas contas e as <strong>reloga</strong> quando necessário — lendo a memória do jogo,
              sem depender de imagem na tela.
            </>
          ),
        },
        {
          tipo: 'lista',
          itens: [
            <>Windows com o <strong>jogo MEGAMU instalado</strong> pelo launcher.</>,
            <>Seu <strong>apelido</strong> e <strong>código</strong> (os mesmos do site).</>,
            <>Não é preciso digitar nenhum endereço/URL — o agente encontra o servidor sozinho.</>,
          ],
        },
      ],
    },
    {
      id: 'agente-instalar',
      titulo: '2. Instalar e entrar',
      resumo: 'Baixar, abrir e fazer login no agente.',
      blocos: [
        {
          tipo: 'passos',
          itens: [
            <>Na página <strong>Download</strong> do site, baixe e execute o <strong>Dashboard.exe</strong>.</>,
            <>Na tela de login do agente, informe seu <strong>apelido</strong> e <strong>código</strong>.</>,
            <>A sessão fica salva com segurança; nas próximas vezes o agente entra sozinho.</>,
          ],
        },
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Barra de status (topo)', descricao: 'Mostra o estado do Backend (conectado), do Agente (parado/rodando) e do "Sync config.ini".' },
            { rotulo: 'Iniciar agente / Parar', descricao: 'Ligam e desligam o relog automático.' },
            { rotulo: 'Sair', descricao: 'Encerra a sessão do agente.' },
          ],
        },
        {
          tipo: 'nota',
          titulo: 'Bandeja do Windows',
          texto: <>O agente mantém um ícone na bandeja (perto do relógio) para continuar rodando em segundo plano.</>,
        },
      ],
    },
    {
      id: 'agente-jogo-conexao',
      titulo: '3. Aba "Jogo & Conexão"',
      resumo: 'Apontar o jogo e escolher o relog offline.',
      blocos: [
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Executável do jogo (.exe)', descricao: 'Aponte o arquivo que abre o MEGAMU (ex.: C:\\Games\\MEGAMU\\MEGAMU.exe).' },
            { rotulo: 'Arquivo config.ini do launcher', descricao: 'Pode deixar vazio para autodetectar. É lido e enviado ao servidor (login + chaves) automaticamente.' },
            { rotulo: 'Detectar launcher / Detectar config.ini', descricao: 'Botões que encontram esses caminhos sozinhos.' },
            { rotulo: 'Também relogar contas que caírem offline (sem morte)', descricao: 'Gatilho extra: reloga contas com off attack ativo que caíram sem ter morrido.' },
          ],
        },
        {
          tipo: 'nota',
          titulo: 'Relog do off attack é sempre automático',
          texto: (
            <>
              Com o agente iniciado, ele <strong>sempre</strong> reloga as contas cujo <code>/offattack</code>{' '}
              venceu — isso não pode ser desligado. A opção de "cair offline sem morte" é um gatilho{' '}
              <strong>adicional</strong>, independente dele. <strong>Mortes nunca são relogadas.</strong>
            </>
          ),
        },
      ],
    },
    {
      id: 'agente-contas',
      titulo: '4. Aba "Cadastro de Contas"',
      resumo: 'Preencher as senhas e ajustes por conta.',
      blocos: [
        {
          tipo: 'paragrafo',
          texto: (
            <>
              As contas vêm do servidor (as que têm status, na mesma ordem do site: Farm, Up, Santa por
              grupo e Outros). Você só precisa preencher a <strong>senha</strong> de cada uma.
            </>
          ),
        },
        {
          tipo: 'lista',
          itens: [
            <>Digite a senha no cartão da conta e clique em <strong>Salvar</strong>; ou use a <strong>Senha padrão</strong> + <strong>Aplicar a todas</strong>; ou <strong>Salvar todas as senhas</strong> de uma vez.</>,
            <><strong>Testar</strong> faz um login de teste de uma conta.</>,
            <>Use a <strong>busca</strong> e os filtros (categoria e grupo santa) para achar contas.</>,
            <><strong>+ Conta manual</strong> adiciona uma conta que não veio do servidor.</>,
          ],
        },
        {
          tipo: 'campos',
          itens: [
            { rotulo: '🔑 senha salva / ⚠ sem senha', descricao: 'Indica se aquela conta já tem senha cadastrada.' },
            { rotulo: 'Não relogar', descricao: 'Chave por conta: o agente ignora aquela conta (off attack vencido e queda) até você desmarcar.' },
            { rotulo: 'Coordenadas de parking', descricao: 'Botão por personagem para definir os pontos de "estacionar" em safezone (usados pela feature de mover — ver a aba Configurações).' },
            { rotulo: 'Dar PT ao grupo', descricao: 'Chave mestra para dar party automaticamente; cada grupo santa tem seu próprio toggle no cabeçalho do grupo.' },
          ],
        },
        {
          tipo: 'nota',
          titulo: 'Onde ficam as senhas',
          texto: (
            <>
              As senhas ficam <strong>só neste computador</strong>, cifradas pelo Windows (DPAPI). Nunca vão
              ao servidor — o agente as digita no login do jogo.
            </>
          ),
        },
      ],
    },
    {
      id: 'agente-configuracoes',
      titulo: '5. Aba "Configurações"',
      resumo: 'Método de automação, Helper, chat, parking e ZEN.',
      blocos: [
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Método de automação', descricao: 'Memória (recomendado — aciona o jogo pela memória, sem mouse/teclado e funcionando com o monitor DESLIGADO) ou Clique (move o mouse e digita na janela; exige o monitor ligado e a janela visível).' },
            { rotulo: 'Helper de farm', descricao: 'Pressiona HOME para abrir/iniciar o Helper depois do login. "Exigir as skills do próprio personagem" evita ligar cedo demais. Há um tempo-limite para ligar o Helper.' },
            { rotulo: 'Comandos no chat', descricao: 'Lista de comandos que o agente digita após logar, na ordem (o /offattack deve ser o último). Cada comando pode valer só em certos status.' },
            { rotulo: 'Parking em safezone', descricao: 'Quando o /offattack é recusado (personagem numa cidade), o agente anda até uma coordenada sorteada da lista daquele personagem. Tem ajustes de tolerância, variação e raio.' },
            { rotulo: 'Aviso de ZEN baixo', descricao: 'O agente lê o ZEN de cada personagem ao relogar e avisa no Telegram quando fica abaixo do valor definido. 0 desliga o aviso.' },
          ],
        },
        {
          tipo: 'nota',
          titulo: 'Modo desenvolvedor',
          texto: (
            <>
              A seção <strong>Avançado — calibração</strong> tem logs detalhados e ajustes técnicos (ex.:
              coordenadas do modo clique). Normalmente não é preciso mexer; use só a pedido do suporte.
            </>
          ),
        },
      ],
    },
    {
      id: 'agente-logs',
      titulo: '6. Aba "Logs & Controle"',
      resumo: 'Rodar, testar e ver a saída ao vivo.',
      blocos: [
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Iniciar agente', descricao: 'Liga o loop de relog (igual ao botão do topo).' },
            { rotulo: 'Inspecionar', descricao: 'Só leitura: anexa ao jogo e mostra o estado atual, sem agir.' },
            { rotulo: 'Testar 1 conta', descricao: 'Roda o fluxo de login de uma conta para validar a configuração.' },
            { rotulo: 'Parar', descricao: 'Interrompe o agente.' },
            { rotulo: 'Salvar config / Limpar log', descricao: 'Salva os ajustes e limpa o console.' },
            { rotulo: 'Abrir pasta de logs / Exportar diagnóstico', descricao: 'Acessa os logs e gera um arquivo de diagnóstico (sem senhas) para enviar ao suporte.' },
          ],
        },
        {
          tipo: 'paragrafo',
          texto: <>Abaixo dos botões há um console que mostra a saída do agente ao vivo.</>,
        },
      ],
    },
    {
      id: 'agente-relog',
      titulo: '7. Como o relog funciona',
      resumo: 'Os gatilhos e as notificações.',
      blocos: [
        {
          tipo: 'lista',
          itens: [
            <><strong>Off attack vencido</strong> — sempre reloga (não desligável).</>,
            <><strong>Caiu offline sem morte</strong> — reloga se você ligar o gatilho na aba Jogo & Conexão.</>,
            <><strong>Morte</strong> — nunca é relogada; uma queda que ainda pode ser morte aguarda a confirmação antes de qualquer ação.</>,
          ],
        },
        {
          tipo: 'nota',
          titulo: 'Notificações',
          texto: (
            <>
              Os avisos de <strong>morte</strong>, <strong>queda</strong> e <strong>ZEN baixo</strong> chegam
              pelo Telegram — configure-o no site, em <strong>Configurações → Telegram</strong>.
            </>
          ),
        },
      ],
    },
    {
      id: 'agente-problemas',
      titulo: '8. Problemas comuns',
      resumo: 'O que fazer quando algo não vai bem.',
      blocos: [
        {
          tipo: 'campos',
          itens: [
            { rotulo: 'Conta com "⚠ sem senha"', descricao: 'Preencha a senha dela na aba Cadastro de Contas e salve.' },
            { rotulo: 'Agente não conecta', descricao: 'Confira sua internet e se você entrou com apelido/código corretos; tente Sair e entrar de novo.' },
            { rotulo: 'O jogo atualizou e o agente travou', descricao: 'O servidor entrega os ajustes internos (RVAs) atualizados automaticamente; aguarde/atualize. Se persistir, avise o suporte.' },
            { rotulo: 'Pedir suporte', descricao: 'Use "Exportar diagnóstico" (aba Logs & Controle) e envie o arquivo gerado — ele não contém senhas.' },
          ],
        },
      ],
    },
  ],
}

export const manualParts: ManualPart[] = [parteSite, parteAgente]
