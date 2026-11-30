# Versões do Portal Biason para as máquinas

Cada pasta `<versão>/` tem o `nucleo.zip` (o núcleo do Agent) e o `manifesto-assinado.json` (versão, piso, commit,
SHA-256 do pacote e de cada arquivo, e a assinatura da chave do Agent). Quem grava é
`agent\build\montar.ps1 -Publicar`, que assina neste PC com a chave cifrada (`tools/publicacao/README.md`).

O Portal lê esta pasta, confere cada versão pela cadeia inteira (raiz → declaração → manifesto → pacote) e distribui
pelos anéis: piloto primeiro, todas 24 h depois. Versão que não confere aparece recusada em **Agents** e não vai a
máquina nenhuma. Na máquina, o Agent confere tudo de novo com a raiz que veio no instalador.

Versão publicada não muda: para corrigir, publique uma versão maior.
