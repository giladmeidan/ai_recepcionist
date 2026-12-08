import { AuthFrame } from "../../../components/auth-frame";

export default function SignInLayout({ children }: { children: React.ReactNode }) {
  return <AuthFrame>{children}</AuthFrame>;
}
