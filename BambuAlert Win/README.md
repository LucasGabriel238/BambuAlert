# Bambu Alertas

Aplicativo Windows para acompanhar tarefas e cadastrar impressoras Bambu Lab A1 na rede local.

## Abas do aplicativo

O aplicativo abre em **Tarefas**. Em **Pendentes**, a lista mostra o tempo desde o aviso. Selecione uma tarefa e clique em **Tarefa concluída** para mover o item para o **Histórico**.

Abra **Impressoras** para cadastrar, importar e testar as A1. Com o aplicativo aberto, as impressoras com IP e código LAN salvos são monitoradas em segundo plano. Erros ativos e impressões finalizadas geram um aviso na tela principal por cerca de 10 segundos e depois aparecem em **Tarefas**. Ao aparecer, cada aviso toca o som escolhido em **Acessibilidade**. Selecione uma impressora para consultar o estado do monitoramento.

Na aba **Instruções**, consulte onde encontrar o IP, o número de série e o código LAN na tela da A1 e como preencher ou importar o cadastro.

Na aba **Acessibilidade**, marque **Tema noturno** para usar a paleta escura. O Bambu Alertas aplica o tema na hora e salva a escolha para a próxima vez que abrir.
Em **Som da notificação**, escolha **Padrão do Windows**, **Mensagem** ou **Lembrete**. Clique em **Testar notificação** para ouvir a opção selecionada. O app guarda a escolha ao fechar.

Ao abrir o app, salvar um cadastro ou importar uma A1, o Bambu Alertas verifica em segundo plano se consegue acessar o serviço MQTT da impressora pela rede local. Os nomes ficam em vermelho quando esse teste de rede falha. Para verificar a autenticação e a leitura de status, use **Testar conexão**.

Para remover cadastros locais, selecione as A1 em **Cadastradas** com **Ctrl + clique** ou **Selecionar todas**. Clique em **Esquecer selecionadas** e confirme. Se houver uma única A1 selecionada, o botão mostra **Esquecer impressora**.

## Primeiro teste com uma A1

1. Instale o [Python 3.14.10](https://www.python.org/downloads/release/python-31410/) ou uma atualização mais recente da série 3.14 com pip e Tcl/Tk. Abra `Abrir Bambu Alertas.bat`. Na primeira abertura a partir do código-fonte, o iniciador baixa a biblioteca MQTT do PyPI, verifica seu SHA-256 e a instala no ambiente do app. Se a dependência vier incluída em um ZIP de distribuição offline, o iniciador usa a cópia do ZIP.
2. Abra a aba **Impressoras**. Com a A1 ligada, confirme que o computador consegue acessar o IP dela pela rede local. Localize o IP, número de série e código de acesso LAN nas configurações da impressora ou no Bambu Studio.
3. Preencha os campos, clique em **Salvar cadastro** e depois em **Testar conexão**. O botão **Nova impressora** permite cadastrar outra A1. Ao selecionar uma impressora cadastrada, o código LAN salvo é preenchido automaticamente.
4. Confira o estado da impressão e, quando a A1 os enviar, os dados do AMS, os diagnósticos e a versão do firmware. A descrição do erro aparece ao lado do código quando consta nas mensagens do Bambu Studio. Se a sessão abrir sem retornar o estado, tente novamente durante uma impressão.

## Importar do Bambu Studio

Clique em **Importar do Bambu Studio**, use **Selecionar todas** ou selecione algumas A1 com **Ctrl + clique** e clique em **Salvar selecionadas**. O app lê os números de série do perfil atual do Windows e procura os IPs e nomes anunciados na rede local. As A1 sem endereço aparecem como **IP pendente**. Você pode selecioná-las na lista de cadastradas e preencher o IP depois.

Marque **Incluir códigos LAN salvos** para aproveitar os códigos disponíveis no Studio. Para revisar uma A1 antes de salvar, selecione só ela e clique em **Preencher cadastro**. A importação funciona com o Studio fechado e você pode continuar enviando impressões pelo Bambu Handy com a A1 conectada à nuvem.

O código LAN é salvo com a proteção da conta do Windows que executa o Bambu Alertas. Para atualizar um código, digite o novo valor e clique em **Salvar cadastro**. Cada teste abre uma sessão MQTT sobre TLS, solicita uma leitura de estado e encerra a conexão.

O arquivo `bambu-printer-ca.pem` contém as autoridades públicas de certificação distribuídas no [repositório do Bambu Studio](https://github.com/bambulab/BambuStudio/blob/master/resources/cert/printer.cer).
