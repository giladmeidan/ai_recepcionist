import { AuthFrame } from "../../../components/auth-frame";

export default function SignUpLayout({ children }: { children: React.ReactNode }) {
  return <AuthFrame>{children}</AuthFrame>;
}
