# Python das automações para as máquinas

Cada pasta `<chave>/<versão>/` (hoje só `python/<versão>/`) tem o `runtime.zip` (um `python-build-standalone` sem o
que a máquina não usa) e o `manifesto-assinado.json` (tipo `runtime`, SHA-256 do pacote e de cada arquivo, assinado
pela chave de conteúdo). Quem grava é `tools/publicacao/publicacao.py assinar-runtime` (`tools/publicacao/README.md`).

O Portal só entrega a versão que passa na cadeia inteira (raiz → declaração → manifesto → pacote); o Agent confere
tudo de novo. Qual versão cada automação usa vem do pacote assinado dela (`.python-version`), nunca do Portal, e
versões diferentes ficam lado a lado na máquina.

Versão publicada não muda: para corrigir, publique outra versão do Python.
