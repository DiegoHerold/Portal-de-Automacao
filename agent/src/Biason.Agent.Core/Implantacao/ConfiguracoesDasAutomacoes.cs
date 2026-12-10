using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Biason.Agent.Comum;
using Biason.Agent.Core.Execucao;

namespace Biason.Agent.Core.Implantacao;

/// <summary>
/// Fase 4, etapa <c>configuracao</c>: a configuração de cada automação nesta máquina, que o Portal manda já resolvida em
/// <c>automations[].configuracao.valores</c> (a geral com a da máquina por cima; nunca segredo). Fica em
/// <c>configuracoes\&lt;chave&gt;\configuracao.json</c>, fora da pasta da versão (preservada quando a versão muda), no
/// formato que o SDK lê (<c>{"chave": valor}</c>, por <c>PORTAL_CONFIGURACAO_ARQUIVO</c>). A pasta tem a permissão de
/// <c>automacoes\</c>: o serviço altera, os usuários (a conta que executa, que roda os testes e as execuções) leem.
/// <para>
/// O instalador a partir da 0.4.0 cria <c>configuracoes\</c>. Numa máquina instalada antes, que chegou à 0.4.0 pela
/// atualização sozinha, o serviço não cria pasta na raiz dos dados: aí a configuração fica em
/// <c>automacoes\.configuracoes\&lt;chave&gt;\</c>, que herda a mesma permissão.
/// </para>
/// No registro do Agent, só as chaves: nunca os valores.
/// </summary>
public sealed partial class ConfiguracoesDasAutomacoes
{
    public const string NomeDoArquivo = "configuracao.json";

    /// <summary>A variável que o SDK lê (<c>portal_automacoes/configuracao.py</c>).</summary>
    public const string VariavelDoArquivo = "PORTAL_CONFIGURACAO_ARQUIVO";

    private readonly string _dados;
    private readonly Registro _registro;
    private readonly Lock _trava = new();
    private string? _pasta;

    public ConfiguracoesDasAutomacoes(string pastaDeDados, Registro registro)
    {
        _dados = pastaDeDados;
        _registro = registro;
    }

    public static string PastaPrincipal(string pastaDeDados) => Path.Combine(pastaDeDados, "configuracoes");

    /// <summary>A pasta para a máquina cujo instalador não criou <c>configuracoes\</c>.</summary>
    public static string PastaReserva(string pastaDeDados) => Path.Combine(pastaDeDados, "automacoes", ".configuracoes");

    /// <summary>O arquivo da configuração da automação, se já foi gravado (as execuções recebem em <see cref="VariavelDoArquivo"/>).</summary>
    public static string? ArquivoExistente(string pastaDeDados, string? chave)
    {
        if (chave is null || !ChaveValida(chave))
        {
            return null;
        }

        return new[] { PastaPrincipal(pastaDeDados), PastaReserva(pastaDeDados) }
            .Select(pasta => Path.Combine(pasta, chave, NomeDoArquivo))
            .FirstOrDefault(File.Exists);
    }

    /// <summary>
    /// Os valores do estado desejado para a automação (<paramref name="item"/>), só dos campos declarados quando a versão
    /// diz quais são (<paramref name="campos"/>; <c>null</c>: o pacote não traz a descrição, vão todos).
    /// </summary>
    public static JsonObject Valores(JsonNode? item, IReadOnlyCollection<string>? campos)
    {
        var valores = new JsonObject();
        if (item?["configuracao"]?["valores"] is JsonObject recebidos)
        {
            foreach ((string chave, JsonNode? valor) in recebidos.OrderBy(p => p.Key, StringComparer.Ordinal))
            {
                if (ChaveDeCampoValida(chave) && (campos is null || campos.Contains(chave)))
                {
                    valores[chave] = valor?.DeepClone();
                }
            }
        }

        return valores;
    }

    /// <summary>A marca da configuração: SHA-256 do JSON canônico (chaves em ordem, sem espaços).</summary>
    public static string Marca(JsonObject valores) =>
        Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(Canonico(valores))));

    /// <summary>JSON com as chaves dos objetos em ordem (o mesmo conteúdo dá sempre o mesmo texto).</summary>
    public static string Canonico(JsonNode? no) => Ordenar(no)?.ToJsonString() ?? "null";

    /// <summary>
    /// Grava <c>configuracoes\&lt;chave&gt;\configuracao.json</c> (atômico) se o conteúdo mudou. <c>Mudou</c>: o arquivo
    /// não existia ou era outro.
    /// </summary>
    public (string Arquivo, string Marca, bool Mudou) Gravar(string chave, JsonObject valores)
    {
        ArgumentNullException.ThrowIfNull(valores);
        if (!ChaveValida(chave))
        {
            throw new FalhaDoPacote("PACKAGE_PREPARATION_FAILED", "chave da automação fora do formato");
        }

        string texto = Canonico(valores);
        string marca = Marca(valores);
        string arquivo = Path.Combine(Pasta(), chave, NomeDoArquivo);
        if (File.Exists(arquivo) && File.ReadAllText(arquivo, Encoding.UTF8) == texto)
        {
            return (arquivo, marca, false);
        }

        ArquivoAtomico.GravarTexto(arquivo, texto);
        _registro.Info("implantacao.configuracao", "configuração da automação gravada", new
        {
            chave,
            campos = valores.Select(p => p.Key).ToList(), // só as chaves
        });
        return (arquivo, marca, true);
    }

    /// <summary>A pasta das configurações: a do instalador, ou a reserva dentro de <c>automacoes\</c> (decidido uma vez).</summary>
    public string Pasta()
    {
        lock (_trava)
        {
            if (_pasta is not null)
            {
                return _pasta;
            }

            string principal = PastaPrincipal(_dados);
            if (!Directory.Exists(principal))
            {
                try
                {
                    Criar(principal);
                }
                catch (UnauthorizedAccessException)
                {
                    string reserva = PastaReserva(_dados);
                    Directory.CreateDirectory(reserva);
                    _registro.Aviso("implantacao.configuracoes_reserva",
                        "o instalador desta máquina não criou a pasta configuracoes; a configuração fica dentro de automacoes",
                        new { pasta = reserva });
                    return _pasta = reserva;
                }
            }

            return _pasta = principal;
        }
    }

    internal static bool ChaveValida(string chave) => chave.Length <= 100 && ChaveDeAutomacao().IsMatch(chave);

    internal static bool ChaveDeCampoValida(string chave) => CampoValido().IsMatch(chave);

    /// <summary>
    /// Fora do instalador (console, testes): a mesma permissão de <c>automacoes\</c> no MSI, sem herança: o serviço (ou quem
    /// roda o núcleo), SYSTEM e Administradores com tudo; os usuários leem.
    /// </summary>
    private static void Criar(string pasta)
    {
        var seguranca = new DirectorySecurity();
        seguranca.SetAccessRuleProtection(isProtected: true, preserveInheritance: false);
        const InheritanceFlags Heranca = InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit;
        using (WindowsIdentity eu = WindowsIdentity.GetCurrent())
        {
            seguranca.AddAccessRule(new FileSystemAccessRule(LancadorPeloHost.DonoDosPipes() ?? eu.User!, FileSystemRights.FullControl,
                Heranca, PropagationFlags.None, AccessControlType.Allow));
        }

        seguranca.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null), FileSystemRights.FullControl,
            Heranca, PropagationFlags.None, AccessControlType.Allow));
        seguranca.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null), FileSystemRights.FullControl,
            Heranca, PropagationFlags.None, AccessControlType.Allow));
        seguranca.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(WellKnownSidType.BuiltinUsersSid, null), FileSystemRights.ReadAndExecute,
            Heranca, PropagationFlags.None, AccessControlType.Allow));
        Directory.CreateDirectory(Path.GetDirectoryName(pasta)!);
        new DirectoryInfo(pasta).Create(seguranca);
    }

    private static JsonNode? Ordenar(JsonNode? no) => no switch
    {
        JsonObject objeto => new JsonObject(objeto.OrderBy(p => p.Key, StringComparer.Ordinal)
            .Select(p => new KeyValuePair<string, JsonNode?>(p.Key, Ordenar(p.Value)))),
        JsonArray lista => new JsonArray(lista.Select(Ordenar).ToArray()),
        _ => no?.DeepClone(),
    };

    /// <summary>A chave da automação (<c>common.schema.json</c>, <c>automation_key</c>): também é nome de pasta.</summary>
    [GeneratedRegex("^[a-z][a-z0-9]*([._-][a-z0-9]+)*$")]
    private static partial Regex ChaveDeAutomacao();

    /// <summary>A chave de um campo da configuração (<c>desired-state.schema.json</c>, <c>valores</c>).</summary>
    [GeneratedRegex("^[a-z][a-z0-9_]{0,59}$")]
    private static partial Regex CampoValido();
}
