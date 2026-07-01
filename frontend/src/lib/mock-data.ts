import type { NavigationGroup } from '../types/ui'

export const navigationGroups: NavigationGroup[] = [
  {
    title: 'Visao geral',
    items: [
      {
        to: '/dashboard',
        label: 'Dashboard',
        shortLabel: 'DG',
        description: 'Painel operacional vivo do sistema.',
        icon: 'dashboard',
      },
      {
        to: '/boss-log',
        label: 'Boss Log',
        shortLabel: 'BL',
        description: 'Registro de kills e contagem de respawn.',
        icon: 'boss-log',
      },
      {
        to: '/events',
        label: 'Eventos',
        shortLabel: 'EV',
        description: 'Horários e contagem regressiva de eventos do servidor.',
        icon: 'events',
      },
    ],
  },
  {
    title: 'Base cadastral',
    items: [
      {
        to: '/characters',
        label: 'Personagens',
        shortLabel: 'PG',
        description: 'Cadastro unificado de login e personagem, organizado por classe.',
        icon: 'characters',
      },
    ],
  },
  {
    title: 'Logistica e controle',
    items: [
      {
        to: '/storage',
        label: 'Baus',
        shortLabel: 'BX',
        description: 'Controle logistico de armazenamento.',
        icon: 'storage',
      },
    ],
  },
  {
    title: 'Sistema',
    items: [
      {
        to: '/download',
        label: 'Download',
        shortLabel: 'DL',
        description: 'Baixe o agente para Windows e configure sua maquina.',
        icon: 'download',
      },
      {
        to: '/settings',
        label: 'Configuracoes',
        shortLabel: 'CF',
        description: 'Aparencia, banco local e integracoes futuras.',
        icon: 'settings',
      },
      {
        to: '/manual',
        label: 'Manual',
        shortLabel: 'MN',
        description: 'Guia de uso do site e do agente.',
        icon: 'manual',
      },
    ],
  },
]
