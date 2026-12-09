using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;

namespace Biason.Agent.Bandeja;

/// <summary>
/// "Assinar versões" (09/12/2026): as versões que o "Publicar automação" do Portal deixa esperando assinatura são
/// assinadas aqui, neste PC, com a chave de conteúdo e a senha. O Portal nunca assina. Antes de pedir a senha, a janela
/// confere o pedido do Portal: o hash é o do manifesto que veio, o tipo é <c>automacao</c> e o pacote, a versão e o
/// commit são os da versão listada. O que a pessoa vê sai do manifesto (o que é assinado), não dos campos soltos.
/// </summary>
public static class AssinaturaDaVersao
{
    public const string Formato = "biason-release/1";
    public const string Tipo = "automacao";

    /// <summary>O que a janela mostra antes de assinar e o manifesto que ela assina.</summary>
    public sealed record Resumo(
        long VersaoId,
        long? AutomationId,
        string Automacao,
        string Chave,
        string Versao,
        string? Repositorio,
        string? Tag,
        string? Ramo,
        string? Commit,
        string PacoteSha256,
        long PacoteTamanho,
        int Arquivos,
        string Entrada,
        string HashDoManifesto,
        DateTimeOffset? ValidoAte,
        IReadOnlySet<string> ChavesDeclaradas,
        JsonObject Manifesto);

    public enum Antes
    {
        /// <summary>A chave de conteúdo deste PC está declarada e vale: pedir a senha e assinar.</summary>
        Assinar,

        /// <summary>Falta declarar (ou renovar) as chaves deste PC, e a conta é de administrador.</summary>
        Configurar,

        /// <summary>Não dá para assinar neste PC agora; o motivo diz por quê.</summary>
        Recusar,
    }

    public sealed record Decisao(Antes Passo, string? Motivo = null);

    /// <summary>Pela situação do Portal (<c>GET /janela/{agent}/assinatura</c>), o que fazer antes do pedido.</summary>
    public static Decisao Decidir(JsonObject situacao)
    {
        switch (ConfiguracaoDaAssinatura.Avaliar(situacao))
        {
            case ConfiguracaoDaAssinatura.Passo.Pronto:
                return AssinaturaDaPasta.ExisteChave
                    ? new Decisao(Antes.Assinar)
                    : new Decisao(Antes.Recusar, $"A chave de conteúdo deste PC não está em {AssinaturaDaPasta.PastaDasChaves}: nada foi assinado.");
            case ConfiguracaoDaAssinatura.Passo.SemARaiz:
                return new Decisao(Antes.Recusar, "A chave deste PC não está declarada no Portal, e a raiz do Portal foi criada em outro PC: "
                    + "assine naquele PC, ou peça a quem tem a raiz para declarar a chave deste.");
        }

        if (situacao["pode_configurar"] is JsonValue pode && pode.TryGetValue(out bool admin) && admin)
        {
            return new Decisao(Antes.Configurar);
        }

        // A declaração vence logo (quem renova é um administrador), mas ainda vale: dá para assinar.
        if (ChaveDestePcDeclarada(situacao) && AssinaturaDaPasta.ExisteChave)
        {
            return new Decisao(Antes.Assinar);
        }

        return new Decisao(Antes.Recusar, "A assinatura ainda não está configurada neste PC: um administrador precisa assinar aqui uma vez, "
            + "para criar a senha de assinatura e declarar as chaves deste PC no Portal.");
    }

    /// <summary>
    /// Confere o pedido do Portal com a versão listada e monta o resumo. Qualquer coisa que não bate:
    /// <see cref="InvalidOperationException"/> com o motivo, antes de pedir a senha.
    /// </summary>
    public static Resumo Conferir(long versaoId, JsonObject pedido, JsonObject listada)
    {
        if (pedido["manifesto"] is not JsonObject manifesto)
        {
            throw Recusa("o Portal não mandou o manifesto.");
        }

        if (Inteiro(pedido["versao_id"]) != versaoId || Inteiro(listada["versao_id"]) != versaoId)
        {
            throw Recusa("o pedido do Portal não é da versão escolhida.");
        }

        if (Texto(manifesto["formato"]) != Formato)
        {
            throw Recusa($"o manifesto não está no formato {Formato}.");
        }

        string? tipo = Texto(manifesto["tipo"]);
        if (tipo != Tipo)
        {
            throw Recusa($"o Portal mandou assinar algo que não é uma automação (tipo {tipo ?? "vazio"}).");
        }

        string hash = AssinaturaDaPasta.HashDoManifesto(manifesto);
        if (!Igual(Texto(pedido["hash_do_manifesto"]), hash))
        {
            throw Recusa("o hash do manifesto não confere com o manifesto que o Portal mandou.");
        }

        var pacote = manifesto["pacote"] as JsonObject;
        string? sha256 = Texto(pacote?["sha256"]);
        long? tamanho = Inteiro(pacote?["tamanho"]);
        if (sha256 is null || !Hex(sha256, 64) || tamanho is not > 0)
        {
            throw Recusa("o manifesto não traz o pacote (SHA-256 e tamanho).");
        }

        if (Texto(listada["pacote_sha256"]) is { Length: > 0 } listado && !Igual(listado, sha256))
        {
            throw Recusa("o SHA-256 do pacote no manifesto não é o da versão listada.");
        }

        string versao = Texto(manifesto["versao"]) is { Length: > 0 } v ? v : throw Recusa("o manifesto não traz a versão.");
        if (Texto(listada["versao"]) is { Length: > 0 } versaoListada && versaoListada != versao)
        {
            throw Recusa("a versão do manifesto não é a da versão listada.");
        }

        string? commit = Texto(manifesto["commit"]);
        if (commit is not null && Texto(listada["commit"]) is { Length: > 0 } commitListado && !Igual(commitListado.Trim(), commit))
        {
            throw Recusa("o commit do manifesto não é o da versão listada.");
        }

        if (manifesto["entrada"] is not JsonObject entrada)
        {
            throw Recusa("o manifesto não diz como a automação roda (entrada).");
        }

        HashSet<string> declaradas = (pedido["chaves_declaradas"] as JsonArray ?? [])
            .Select(Texto).OfType<string>().ToHashSet(StringComparer.Ordinal);
        if (declaradas.Count == 0)
        {
            throw Recusa("o Portal não mandou as chaves de conteúdo declaradas.");
        }

        DateTimeOffset? validoAte = DateTimeOffset.TryParse(Texto(pedido["expira_em"]), CultureInfo.InvariantCulture,
            DateTimeStyles.AssumeUniversal, out DateTimeOffset ate) ? ate : null;
        string automacao = Texto(pedido["automacao"]) ?? Texto(listada["automacao"]) ?? Texto(manifesto["chave"]) ?? "Automação";
        return new Resumo(
            versaoId,
            Inteiro(pedido["automation_id"]) ?? Inteiro(listada["automation_id"]),
            Limitar(automacao, 200),
            Texto(manifesto["chave"]) ?? "",
            versao,
            Opcional(listada["repositorio"]),
            Opcional(listada["tag"]),
            Opcional(listada["ramo"]),
            commit,
            sha256.ToLowerInvariant(),
            tamanho.Value,
            (manifesto["arquivos"] as JsonArray)?.Count ?? 0,
            DescreverEntrada(entrada),
            hash,
            validoAte,
            declaradas,
            manifesto);
    }

    /// <summary>O texto da confirmação: o commit, o SHA-256 do pacote e o hash do manifesto inteiros.</summary>
    public static string TextoDaConfirmacao(Resumo resumo)
    {
        var texto = new StringBuilder();
        texto.Append("Assinar esta versão neste PC?\n\n");
        texto.Append($"Automação: {resumo.Automacao}\n");
        texto.Append($"Versão: {resumo.Versao}{(resumo.Chave.Length > 0 ? $" ({resumo.Chave})" : "")}\n");
        texto.Append($"Repositório: {resumo.Repositorio ?? "não informado"}\n");
        if (resumo.Tag is not null)
        {
            texto.Append($"Tag: {resumo.Tag}\n");
        }

        if (resumo.Ramo is not null)
        {
            texto.Append($"Ramo: {resumo.Ramo}\n");
        }

        texto.Append($"Commit: {resumo.Commit ?? "não consta no manifesto"}\n");
        texto.Append($"SHA-256 do pacote: {resumo.PacoteSha256}\n");
        texto.Append($"Tamanho do pacote: {Tamanho(resumo.PacoteTamanho)}\n");
        texto.Append($"Arquivos no pacote: {resumo.Arquivos}\n");
        texto.Append($"Como roda: {resumo.Entrada}\n");
        texto.Append($"Hash do manifesto: {resumo.HashDoManifesto}\n");
        if (resumo.ValidoAte is { } ate)
        {
            texto.Append($"Pedido válido até: {ate.ToLocalTime().ToString("dd/MM/yyyy 'às' HH:mm", CultureInfo.InvariantCulture)}\n");
        }

        texto.Append("\nAssinada, esta versão pode rodar nas máquinas do Portal. Confirme só se você conhece esta origem e este commit.");
        return texto.ToString();
    }

    /// <summary>Como o Agent roda o pacote, em palavras (a entrada assinada; o Portal não manda linha de comando).</summary>
    public static string DescreverEntrada(JsonObject entrada)
    {
        string? modulo = Texto(entrada["modulo"]);
        string? caminho = Texto(entrada["caminho"]);
        string tipo = Texto(entrada["tipo"]) ?? "";
        string comando = tipo switch
        {
            "python-module" => $"python -m {modulo}",
            "python-function" => $"Python, função {Texto(entrada["funcao"])} de {modulo}",
            "powershell-script" => $"PowerShell, {caminho}",
            "executable" => $"programa {caminho}",
            _ => $"tipo {(tipo.Length == 0 ? "não informado" : tipo)}",
        };
        var argumentos = (entrada["argumentos"] as JsonArray ?? []).Select(Texto).OfType<string>()
            .Select(a => a.Length == 0 || a.Any(char.IsWhiteSpace) ? $"\"{a}\"" : a).ToList();
        if (argumentos.Count > 0)
        {
            comando += $" {string.Join(' ', argumentos)}";
        }

        string modo = Texto(entrada["modo"]) switch
        {
            "tela" => "na tela (ocupa a máquina sozinha)",
            "navegador" => "com navegador",
            "segundo_plano" => "em segundo plano",
            _ => "modo não informado",
        };
        return $"{Limitar(comando, 400)}, {modo}";
    }

    /// <summary>A chave aberta é uma das chaves de conteúdo declaradas no Portal; senão nada é assinado.</summary>
    public static string ConferirChave(ECDsa chave, IReadOnlySet<string> declaradas)
    {
        string keyId = AssinaturaDaPasta.KeyId(chave);
        if (!declaradas.Contains(keyId))
        {
            throw new InvalidOperationException(
                $"Nada foi assinado: a chave deste PC ({keyId}) não é uma chave de conteúdo declarada no Portal.");
        }

        return keyId;
    }

    /// <summary>A chave de conteúdo deste PC está na declaração vigente e válida do Portal.</summary>
    public static bool ChaveDestePcDeclarada(JsonObject situacao)
    {
        string? local = ConfiguracaoDaAssinatura.KeyIdLocal("conteudo");
        var declaracao = situacao["declaracao"] as JsonObject;
        return local is not null && declaracao?["valida"] is JsonValue valida && valida.TryGetValue(out bool vale) && vale
            && (declaracao["chaves"] as JsonArray ?? []).Any(c => Texto(c?["key_id"]) == local && Texto(c?["papel"]) == "conteudo");
    }

    /// <summary>"1,5 MB (1.572.864 bytes)". À mão: o Agent roda sem as culturas do Windows (globalização invariante).</summary>
    public static string Tamanho(long bytes)
    {
        string inteiro = bytes.ToString("N0", CultureInfo.InvariantCulture).Replace(',', '.');
        static string Decimal(double valor) => valor.ToString("0.#", CultureInfo.InvariantCulture).Replace('.', ',');
        return bytes switch
        {
            < 1024 => $"{inteiro} bytes",
            < 1024 * 1024 => $"{Decimal(bytes / 1024d)} KB ({inteiro} bytes)",
            _ => $"{Decimal(bytes / (1024d * 1024d))} MB ({inteiro} bytes)",
        };
    }

    private static InvalidOperationException Recusa(string motivo) => new($"Nada foi assinado: {motivo}");

    private static bool Igual(string? a, string b) => a is not null && string.Equals(a, b, StringComparison.OrdinalIgnoreCase);

    private static bool Hex(string texto, int tamanho) => texto.Length == tamanho && texto.All(Uri.IsHexDigit);

    private static string Limitar(string texto, int maximo) => texto.Length <= maximo ? texto : texto[..maximo] + "…";

    private static string? Opcional(JsonNode? no) => Texto(no) is { } texto && texto.Trim().Length > 0 ? Limitar(texto.Trim(), 300) : null;

    internal static string? Texto(JsonNode? no) => no is JsonValue v && v.TryGetValue(out string? s) ? s : null;

    internal static long? Inteiro(JsonNode? no) =>
        no is not JsonValue v ? null : v.TryGetValue(out long l) ? l : v.TryGetValue(out int i) ? i : null;
}

/// <summary>O que a janela pede para a pessoa digitar a senha (a caixa nativa: a senha nunca passa pela página).</summary>
public sealed record PedidoDeSenha(string Titulo, string Texto, bool Criar, string? Aviso);

/// <summary>
/// O "Assinar" de uma versão, de ponta a ponta, com a janela por fora (o Portal pela sessão da janela, a confirmação e a
/// caixa da senha), para os testes rodarem sem tela. A resposta vai para a página: <c>ok</c> (assinada), <c>cancelada</c>,
/// <c>recusada</c> (com o motivo do Portal ou da conferência), <c>sem_acesso</c> ou <c>indisponivel</c>. Nunca leva a
/// senha, a chave nem o envelope.
/// </summary>
/// <param name="portal">Rota relativa a <c>janela/{agent}/</c> e o corpo (sem corpo, GET) → <c>{estado, dados?, mensagem?}</c>.</param>
/// <param name="confirmar">Mostra o resumo e devolve <c>true</c> só com o Sim.</param>
/// <param name="pedirSenha">A senha digitada, ou <c>null</c> se a pessoa cancelou.</param>
public sealed class AssinarVersao(
    Func<string, JsonObject?, Task<JsonObject>> portal,
    Func<string, bool> confirmar,
    Func<PedidoDeSenha, string?> pedirSenha)
{
    public const int Tentativas = 5;
    public const string TituloDaSenha = "Portal Biason · assinar versão";
    public const string TituloDaConfiguracao = "Portal Biason · senha de assinatura";

    public async Task<JsonObject> AssinarAsync(long versaoId)
    {
        ECDsa? chave = null;
        try
        {
            // 1. Dá para assinar neste PC? (a chave de conteúdo daqui declarada no Portal)
            JsonObject situacao = await portal("assinatura", null);
            if (Falhou(situacao) is { } semSituacao)
            {
                return semSituacao;
            }

            JsonObject dadosDaSituacao = situacao["dados"] as JsonObject ?? throw new InvalidOperationException("O Portal não mandou a situação da assinatura.");
            AssinaturaDaVersao.Decisao decisao = AssinaturaDaVersao.Decidir(dadosDaSituacao);
            if (decisao.Passo == AssinaturaDaVersao.Antes.Recusar)
            {
                return Resultado("recusada", decisao.Motivo ?? "Não dá para assinar neste PC agora.");
            }

            if (decisao.Passo == AssinaturaDaVersao.Antes.Configurar)
            {
                (chave, JsonObject? parou) = await ConfigurarAsync(dadosDaSituacao);
                if (parou is not null)
                {
                    return parou;
                }
            }

            // 2. A versão ainda espera assinatura (a lista do Portal traz a origem: repositório, tag, ramo, commit).
            JsonObject lista = await portal("versoes-para-assinar", null);
            if (Falhou(lista) is { } semLista)
            {
                return semLista;
            }

            JsonObject? listada = (lista["dados"]?["versoes"] as JsonArray)?.OfType<JsonObject>()
                .FirstOrDefault(v => AssinaturaDaVersao.Inteiro(v["versao_id"]) == versaoId);
            if (listada is null)
            {
                return Resultado("recusada", "Esta versão não está mais esperando assinatura: ela já foi assinada, foi bloqueada "
                    + "ou a sua conta não aprova esta automação.");
            }

            // 3. O pedido e a conferência local, antes da senha.
            JsonObject pedido = await portal($"versoes/{versaoId}/assinatura/pedido", new JsonObject());
            if (Falhou(pedido) is { } semPedido)
            {
                return semPedido;
            }

            AssinaturaDaVersao.Resumo resumo = AssinaturaDaVersao.Conferir(
                versaoId, pedido["dados"] as JsonObject ?? throw new InvalidOperationException("O Portal não mandou o pedido de assinatura."), listada);

            // 4. A pessoa vê o que vai assinar; só com o Sim a senha é pedida.
            if (!confirmar(AssinaturaDaVersao.TextoDaConfirmacao(resumo)))
            {
                return Cancelada();
            }

            chave ??= await AbrirAChaveAsync(resumo);
            if (chave is null)
            {
                return Cancelada();
            }

            string keyId = AssinaturaDaVersao.ConferirChave(chave, resumo.ChavesDeclaradas);
            JsonObject envelope = AssinaturaDaPasta.Assinar(resumo.Manifesto, chave);
            chave.Dispose();
            chave = null;

            // 5. O envelope vai ao Portal, que confere a cadeia e o pacote e publica.
            JsonObject resposta = await portal($"versoes/{versaoId}/assinatura", new JsonObject { ["envelope"] = envelope });
            if (Falhou(resposta) is { } recusada)
            {
                return recusada;
            }

            return new JsonObject
            {
                ["estado"] = "ok",
                ["mensagem"] = $"{resumo.Automacao} {resumo.Versao} assinada neste PC. O Portal já pode mandá-la às máquinas.",
                ["dados"] = new JsonObject
                {
                    ["versao_id"] = versaoId,
                    ["automation_id"] = resumo.AutomationId,
                    ["key_id"] = keyId,
                    ["hash_do_manifesto"] = resumo.HashDoManifesto,
                },
            };
        }
        catch (InvalidOperationException ex)
        {
            return Resultado("recusada", ex.Message);
        }
        catch (CryptographicException)
        {
            return Resultado("recusada", "Nada foi assinado: não deu para usar a chave de assinatura deste PC.");
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return Resultado("recusada", $"Nada foi assinado: não deu para ler as chaves em {AssinaturaDaPasta.PastaDasChaves}.");
        }
        finally
        {
            chave?.Dispose();
        }
    }

    /// <summary>
    /// A primeira vez (ou a renovação), só administrador: a senha de assinatura cria o que falta e a raiz assina a
    /// declaração, que vai ao Portal. A chave de conteúdo aberta segue para esta assinatura, sem pedir a senha de novo.
    /// </summary>
    private async Task<(ECDsa? Chave, JsonObject? Parou)> ConfigurarAsync(JsonObject situacao)
    {
        bool primeira = ConfiguracaoDaAssinatura.Primeira;
        string texto = primeira
            ? "Primeira assinatura neste PC: crie a senha de assinatura. Ela protege as chaves que assinam as versões, guardadas "
              + $"cifradas em {AssinaturaDaPasta.PastaDasChaves}. Guarde a senha num cofre de senhas: sem ela, não dá para assinar de novo."
            : "As chaves deste PC precisam ser declaradas (ou renovadas) no Portal. Digite a senha de assinatura.";
        string? aviso = null;
        for (int tentativa = 0; tentativa < Tentativas; tentativa++)
        {
            string? senha = pedirSenha(new PedidoDeSenha(TituloDaConfiguracao, texto, primeira, aviso));
            if (senha is null)
            {
                return (null, Cancelada());
            }

            ConfiguracaoDaAssinatura.Feito feito;
            try
            {
                feito = await Task.Run(() => ConfiguracaoDaAssinatura.Configurar(situacao, senha, DateTimeOffset.UtcNow));
            }
            catch (ConfiguracaoDaAssinatura.SenhaNaoConfere)
            {
                aviso = "A senha não confere.";
                continue;
            }
            finally
            {
                senha = null;
            }

            JsonObject resposta;
            try
            {
                resposta = await portal("assinatura", feito.Corpo);
            }
            catch
            {
                feito.Conteudo.Dispose();
                throw;
            }

            if (Falhou(resposta, "Só um administrador configura a assinatura deste PC.") is { } parou)
            {
                feito.Conteudo.Dispose();
                return (null, parou);
            }

            return (feito.Conteudo, null);
        }

        return (null, Resultado("recusada", "Senha errada vezes demais: nada foi configurado."));
    }

    private async Task<ECDsa?> AbrirAChaveAsync(AssinaturaDaVersao.Resumo resumo)
    {
        string texto = $"Digite a senha de assinatura deste PC para assinar {resumo.Automacao} {resumo.Versao}. "
            + "A senha abre a chave de conteúdo guardada neste PC e não vai para o Portal.";
        string? aviso = null;
        for (int tentativa = 0; tentativa < Tentativas; tentativa++)
        {
            string? senha = pedirSenha(new PedidoDeSenha(TituloDaSenha, texto, false, aviso));
            if (senha is null)
            {
                return null;
            }

            ECDsa? chave = await Task.Run(() => AssinaturaDaPasta.AbrirChave(senha));
            senha = null;
            if (chave is not null)
            {
                return chave;
            }

            aviso = "A senha não confere.";
        }

        throw new InvalidOperationException("Senha errada vezes demais: nada foi assinado.");
    }

    /// <summary>A resposta do Portal não é <c>ok</c>: o que a página mostra.</summary>
    private static JsonObject? Falhou(JsonObject resposta, string? semAcesso = null)
    {
        string? estado = AssinaturaDaVersao.Texto(resposta["estado"]);
        if (estado == "ok")
        {
            return null;
        }

        if (estado == "sem_acesso")
        {
            return Resultado("sem_acesso", semAcesso
                ?? "Confirme sua conta em Diagnóstico. Para assinar, a conta precisa poder aprovar a automação.");
        }

        return AssinaturaDaVersao.Texto(resposta["mensagem"]) is { Length: > 0 } mensagem
            ? Resultado("recusada", $"O Portal recusou: {mensagem}")
            : Resultado("indisponivel", "Não foi possível falar com o Portal agora. Nada foi assinado.");
    }

    private static JsonObject Cancelada() => Resultado("cancelada", "Assinatura cancelada. Nada foi enviado ao Portal.");

    private static JsonObject Resultado(string estado, string mensagem) => new() { ["estado"] = estado, ["mensagem"] = mensagem };
}
