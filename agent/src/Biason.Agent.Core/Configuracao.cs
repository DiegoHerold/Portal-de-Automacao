using System.Globalization;
using System.Net.NetworkInformation;
using System.Text.RegularExpressions;

namespace Biason.Agent.Core;

public enum ModoDaIdentidade
{
    /// <summary>TPM se a máquina tiver; senão, chave em software (identidade fraca).</summary>
    Automatico,

    /// <summary>Sempre em software: testes e a máquina que não pode usar o TPM.</summary>
    Software,
}

/// <summary>
/// O que o núcleo precisa para rodar. O vigia monta isso a partir do que o instalador gravou (endereço do Portal,
/// CA e pastas); nos testes, vem da linha de comando.
/// </summary>
public sealed partial record Configuracao
{
    public required Uri Portal { get; init; }

    /// <summary>Arquivo PEM com a CA interna. Só ela vale para o Portal (S4): o repositório do Windows não entra.</summary>
    public required string ArquivoDaCa { get; init; }

    /// <summary><c>ProgramData\Portal Biason</c>, ou uma pasta temporária nos testes.</summary>
    public required string PastaDeDados { get; init; }

    public required string NomeDaMaquina { get; init; }

    public required string Hostname { get; init; }

    public ModoDaIdentidade Identidade { get; init; } = ModoDaIdentidade.Automatico;

    /// <summary>Também escreve no log "Portal Biason" do Windows (o instalador registra a origem).</summary>
    public bool LogDoWindows { get; init; }

    public bool LogNoConsole { get; init; }

    /// <summary>Encerra quando a entrada padrão fecha: é assim que o vigia pede para parar.</summary>
    public bool PararQuandoEntradaFechar { get; init; }

    /// <summary>
    /// Depois de ser substituída por outra conexão com a mesma identidade (4000), quanto espera antes de tentar de novo,
    /// com a mesma instância. Se a outra for um clone, o Portal vê a volta e põe as duas em quarentena.
    /// </summary>
    public TimeSpan EsperaDepoisDeSubstituida { get; init; } = TimeSpan.FromMinutes(10);

    /// <summary>Só para os testes simularem máquinas diferentes atrás do nginx (o limite de cadastro é por IP).</summary>
    public string? CabecalhoXForwardedFor { get; init; }

    /// <summary>
    /// A raiz de confiança pinada (<c>confianca\raiz.pem</c>, do instalador). Sem ela, nenhuma versão nova é aceita (S7):
    /// a conferência recusa com <c>RAIZ_INVALIDA</c>.
    /// </summary>
    public string? ArquivoDaRaiz { get; init; }

    /// <summary>Só nos testes: o passo da troca de versão em que o núcleo morre de repente, uma vez (<c>--falhar-em</c>).</summary>
    public string? FalharEm { get; init; }

    /// <summary>
    /// Fase 5: as contas do Windows que executam automações (SIDs; na máquina dedicada, o robô). Só elas conectam no pipe
    /// do host de sessão e no canal de cada execução. Vazio: o Agent não executa e recusa as ofertas.
    /// </summary>
    public IReadOnlyList<string> ContasQueExecutam { get; init; } = [];

    /// <summary>O nome do pipe do host de sessão (outro só nos testes).</summary>
    public string PipeDaSessao { get; init; } = "PortalBiason.Sessao";

    /// <summary>O nome do pipe da janela (Fase 5b: o Rodar das pastas locais; outro só nos testes).</summary>
    public string PipeDaJanela { get; init; } = "PortalBiason.Janela";

    /// <summary>
    /// Agent 0.5.0 (<c>contracts/dados/v1</c>, ADR-072): a porta TCP em que o Agent abre, só durante uma transferência
    /// autorizada pelo Portal, o envio dos dados para outro Agent (a regra do firewall do instalador é para ela). 0: porta
    /// livre qualquer, só na volta da máquina (os testes).
    /// </summary>
    public int PortaDeTransferencia { get; init; } = Dados.ProtocoloDaTransferencia.PortaPadrao;

    public string PastaDoEstado => Path.Combine(PastaDeDados, "estado");

    public string PastaDoStatus => Path.Combine(PastaDeDados, "status");

    public string PastaDosLogs => Path.Combine(PastaDeDados, "logs");

    public static string NomeDestaMaquina()
    {
        return LimparNome(Environment.MachineName, permitirPonto: false);
    }

    public static string HostnameDestaMaquina()
    {
        string nome = Environment.MachineName.ToLowerInvariant();
        string dominio = "";
        try
        {
            dominio = IPGlobalProperties.GetIPGlobalProperties().DomainName.ToLowerInvariant();
        }
        catch (NetworkInformationException)
        {
        }

        string completo = string.IsNullOrWhiteSpace(dominio) ? nome : $"{nome}.{dominio}";
        return FormatoDoHostname().IsMatch(completo) ? completo : LimparNome(nome, permitirPonto: false).ToLowerInvariant();
    }

    /// <summary>O contrato aceita letras, números, <c>.</c>, <c>_</c> e <c>-</c> (até 64); o resto vira <c>-</c>.</summary>
    internal static string LimparNome(string nome, bool permitirPonto)
    {
        var limpo = new System.Text.StringBuilder();
        foreach (char c in nome)
        {
            bool aceito = char.IsAsciiLetterOrDigit(c) || c == '-' || c == '_' || (permitirPonto && c == '.');
            limpo.Append(aceito ? c : '-');
        }

        string resultado = limpo.ToString().Trim('-', '_', '.');
        if (resultado.Length == 0)
        {
            resultado = "MAQUINA";
        }

        return resultado.Length > 64 ? resultado[..64] : resultado;
    }

    [GeneratedRegex("^[A-Za-z0-9]([A-Za-z0-9-]{0,62})(\\.[A-Za-z0-9-]{1,63})*$")]
    private static partial Regex FormatoDoHostname();

    /// <summary>
    /// Lê a linha de comando: <c>--portal</c>, <c>--ca</c>, <c>--dados</c> são obrigatórios; o resto é opcional.
    /// </summary>
    public static Configuracao LerArgumentos(IReadOnlyList<string> argumentos)
    {
        var valores = new Dictionary<string, string>(StringComparer.Ordinal);
        var chaves = new HashSet<string>(StringComparer.Ordinal);
        for (int i = 0; i < argumentos.Count; i++)
        {
            string atual = argumentos[i];
            if (!atual.StartsWith("--", StringComparison.Ordinal))
            {
                throw new ArgumentException($"argumento inesperado: {atual}");
            }

            bool temValor = i + 1 < argumentos.Count && !argumentos[i + 1].StartsWith("--", StringComparison.Ordinal);
            if (temValor)
            {
                valores[atual] = argumentos[i + 1];
                i++;
            }
            else
            {
                chaves.Add(atual);
            }
        }

        string portal = Obrigatorio(valores, "--portal");
        if (!Uri.TryCreate(portal, UriKind.Absolute, out Uri? uri) || uri.Scheme != Uri.UriSchemeHttps)
        {
            throw new ArgumentException("--portal precisa ser um endereço https:// (S4: só HTTPS com a CA fixada)");
        }

        string? segundos = valores.GetValueOrDefault("--espera-depois-de-substituida");
        return new Configuracao
        {
            Portal = new Uri(uri.GetLeftPart(UriPartial.Authority)),
            ArquivoDaCa = Obrigatorio(valores, "--ca"),
            PastaDeDados = Obrigatorio(valores, "--dados"),
            NomeDaMaquina = LimparNome(valores.GetValueOrDefault("--nome") ?? NomeDestaMaquina(), permitirPonto: false),
            Hostname = valores.GetValueOrDefault("--hostname") ?? HostnameDestaMaquina(),
            Identidade = valores.GetValueOrDefault("--identidade") == "software" ? ModoDaIdentidade.Software : ModoDaIdentidade.Automatico,
            LogDoWindows = chaves.Contains("--log-do-windows"),
            LogNoConsole = chaves.Contains("--console"),
            PararQuandoEntradaFechar = chaves.Contains("--parar-quando-entrada-fechar"),
            EsperaDepoisDeSubstituida = segundos is null
                ? TimeSpan.FromMinutes(10)
                : TimeSpan.FromSeconds(double.Parse(segundos, CultureInfo.InvariantCulture)),
            CabecalhoXForwardedFor = valores.GetValueOrDefault("--x-forwarded-for"),
            ArquivoDaRaiz = valores.GetValueOrDefault("--raiz"),
            FalharEm = valores.GetValueOrDefault("--falhar-em"),
            ContasQueExecutam = (valores.GetValueOrDefault("--contas-que-executam") ?? "")
                .Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
                .Select(sid => new System.Security.Principal.SecurityIdentifier(sid).Value)
                .ToList(),
            PipeDaSessao = valores.GetValueOrDefault("--pipe-da-sessao") ?? "PortalBiason.Sessao",
            PipeDaJanela = valores.GetValueOrDefault("--pipe-da-janela") ?? "PortalBiason.Janela",
            PortaDeTransferencia = valores.GetValueOrDefault("--porta-de-transferencia") is { } porta
                ? int.Parse(porta, CultureInfo.InvariantCulture) is var n && n is >= 0 and <= 65535 ? n : throw new ArgumentException("--porta-de-transferencia fora de 0 a 65535")
                : Dados.ProtocoloDaTransferencia.PortaPadrao,
        };
    }

    private static string Obrigatorio(Dictionary<string, string> valores, string nome)
    {
        if (!valores.TryGetValue(nome, out string? valor) || string.IsNullOrWhiteSpace(valor))
        {
            throw new ArgumentException($"falta {nome}");
        }

        return valor;
    }
}
