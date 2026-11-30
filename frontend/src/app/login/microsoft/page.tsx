import { LoginMicrosoft } from "@/components/auth/login-microsoft";
import { TelaDeAcesso } from "@/components/auth/tela-de-acesso";

export default function LoginMicrosoftPage() {
  return (
    <TelaDeAcesso titulo="Entrar com Microsoft">
      <LoginMicrosoft />
    </TelaDeAcesso>
  );
}
