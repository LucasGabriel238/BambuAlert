# BambuAlert

O BambuAlert monitora impressoras Bambu Lab A1 com ou sem AMS Lite na rede local. Há versões para Windows e macOS. O aplicativo precisa estar aberto para acompanhar as impressoras.

- **Visão geral** mostra estado, progresso, tempo restante, temperatura do bico e da mesa e cores do AMS quando a impressora envia esses dados.
- **Tarefas** reúne avisos de impressão finalizada e problemas que precisam de atenção, como falta de filamento. A notificação toca e fica na tela por cerca de 10 segundos. Depois, a pendência mostra há quanto tempo foi avisada. Use **Tarefa concluída** para movê-la ao histórico. O aplicativo remove do histórico as tarefas concluídas há mais de 15 dias.
- **Acessibilidade** oferece tema noturno, idiomas, sons, volume, tamanho do aviso e um botão para testar a notificação.

## Baixar o projeto

Clone o repositório ou use **Code → Download ZIP** no GitHub e extraia o arquivo. O ZIP gerado pelo GitHub contém o código-fonte. Preserve os arquivos de cada versão juntos na pasta correspondente.

```sh
git clone https://github.com/LucasGabriel238/BambuAlert.git
```

## Instalar no Windows

1. Instale o [Python 3.14.10](https://www.python.org/downloads/release/python-31410/) ou uma atualização mais recente da série 3.14. Se personalizar a instalação, mantenha **pip** e **Tcl/Tk**.
2. Abra a pasta [BambuAlert Win](BambuAlert%20Win) e execute **Abrir Bambu Alertas.bat**.
3. Na primeira execução a partir do código-fonte, conecte-se à internet para o iniciador criar o ambiente Python do app e instalar a biblioteca MQTT.

## Instalar no macOS

1. Instale o [Python 3.14.10 para macOS](https://www.python.org/downloads/release/python-31410/) ou uma atualização mais recente da série 3.14. O instalador do python.org inclui Tk.
2. Abra a pasta [BambuAlert Mac](BambuAlert%20Mac) e execute **Abrir Bambu Alertas.command**. Se o arquivo perdeu a permissão de execução ao ser copiado, digite `sh` seguido de um espaço no Terminal, arraste o arquivo para a janela e pressione Return.
3. Na primeira execução a partir do código-fonte, conecte-se à internet para instalar a biblioteca MQTT. Se o macOS solicitar acesso à rede local, permita o acesso para que o app possa alcançar as impressoras.

O iniciador baixa a versão de `paho-mqtt` fixada em `requirements.txt` e confere o SHA-256 antes de instalar. Depois dessa preparação, o monitoramento usa a rede local. Os ZIPs de distribuição com a dependência incluída são opcionais para instalações offline e ficam fora do Git.

## Cadastrar uma A1

1. Ligue a impressora e confirme que o computador consegue alcançá-la pela rede local.
2. Na aba **Impressoras**, informe o endereço IP, o número de série e o código de acesso LAN. A aba **Instruções** mostra onde encontrar esses dados.
3. Clique em **Salvar cadastro** e **Testar conexão**. Cadastre as demais A1 da mesma forma.

O Bambu Studio é opcional. Se estiver instalado, use **Importar do Bambu Studio** para aproveitar os cadastros disponíveis no seu perfil. A importação de códigos LAN salvos é opcional.

## Dados locais

O aplicativo cria `impressoras.sqlite3` automaticamente no primeiro uso. Uma nova instalação em um perfil sem dados anteriores começa com a lista de impressoras vazia.

| Sistema | Pasta de dados |
| --- | --- |
| Windows | `%LOCALAPPDATA%\BambuAlertas` |
| macOS | `~/Library/Application Support/BambuAlertas` |

Os cadastros, as tarefas e as preferências ficam no banco local. O código LAN é protegido pela conta do Windows ou guardado nas Chaves do macOS. O repositório distribui o código, os recursos do aplicativo e a configuração das dependências.
