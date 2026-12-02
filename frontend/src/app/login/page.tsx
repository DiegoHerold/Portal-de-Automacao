import { AcessoDaJanela } from "@/components/auth/acesso-da-janela";
import { LoginDaJanela } from "@/components/auth/login-da-janela";
import { LoginForm } from "@/components/auth/login-form";
import { TelaDeAcesso } from "@/components/auth/tela-de-acesso";

/**
 * `?janela=<agent_id>`: veio da janela da máquina (o Portal Biason): o login compacto dela, com o mesmo formulário, e a
 * sessão sai só daquela máquina (Fase 5c).
 */
export default async function LoginPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { janela } = await searchParams;
  if (typeof janela === "string" && /^[\w-]{1,80}$/.test(janela)) {
    return (
      <AcessoDaJanela>
        <LoginDaJanela janela={janela} />
      </AcessoDaJanela>
    );
  }
  return (
    <TelaDeAcesso titulo="Entrar">
      <LoginForm />
    </TelaDeAcesso>
  );
}
