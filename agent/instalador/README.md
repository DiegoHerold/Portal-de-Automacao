# O instalador que o Portal oferece para baixar

O `PortalBiasonSetup.exe` desta pasta (o instalador do Portal Biason, o Agent) é o que o Portal oferece em **Máquinas** e em **Agents**. Quem gera é
`agent\build\montar.ps1 -ParaOProjeto` (com a CA do Portal e o certificado de assinatura), que grava também o
`instalador.json`: versão, SHA-256, tamanho, o endereço do Portal para onde o instalador aponta e se saiu
assinado. O Portal confere o SHA-256 antes de entregar. Montagem de teste (Portal em `localhost`) não entra aqui.
