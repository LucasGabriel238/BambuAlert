# Bambu Alertas para macOS

A versão para macOS inclui a visão geral das A1, os filtros, os detalhes da impressão, as notificações de aproximadamente 10 segundos e o histórico de tarefas.

## Abrir no Mac

1. Instale o [Python 3.14.10 ou uma versão corrigida mais recente para macOS](https://www.python.org/downloads/macos/). O instalador do python.org inclui Tk e oferece uma versão para Apple Silicon e Intel.
2. Abra **Abrir Bambu Alertas.command**. Na primeira abertura a partir do código-fonte, o iniciador baixa a biblioteca MQTT do PyPI, verifica seu SHA-256 e a instala no ambiente do app. Se a dependência vier incluída em um ZIP de distribuição offline, o iniciador usa a cópia do ZIP.
3. Se o macOS pedir permissão para acessar a rede local, permita o acesso para encontrar e monitorar as impressoras. A opção fica em **Ajustes do Sistema → Privacidade e Segurança → Rede Local**.

Todos os arquivos devem permanecer na mesma pasta do iniciador. Se você copiou os arquivos soltos e ele perdeu a permissão de execução, digite **sh** seguido de espaço no Terminal, arraste **Abrir Bambu Alertas.command** para a janela e pressione Return.

## Usar com uma A1

Abra **Impressoras** para cadastrar a A1 ou importar os dados do Bambu Studio instalado no Mac. Selecione a impressora e clique em **Testar conexão** para conferir o acesso. Use **Visão geral** para acompanhar o estado, o progresso, as temperaturas e o AMS das impressoras cadastradas.

Os cadastros, tarefas e preferências da versão Mac ficam em **~/Library/Application Support/BambuAlertas**. Os códigos LAN ficam nas Chaves do macOS. Você pode importar os dados que o Bambu Studio já conhece no Mac ou cadastrar suas impressoras manualmente. Os códigos protegidos no Windows são específicos daquele computador.

Em **Acessibilidade**, escolha um dos sons disponíveis e clique em **Testar notificação** para ouvir o som e ver o aviso.

O arquivo **bambu-printer-ca.pem** contém as autoridades públicas de certificação distribuídas pelo [Bambu Studio](https://github.com/bambulab/BambuStudio/blob/master/resources/cert/printer.cer).
