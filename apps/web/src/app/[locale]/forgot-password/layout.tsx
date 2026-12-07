import { HeaderFrame } from "../../../components/header-frame";

export default function ForgotPasswordLayout({ children }: { children: React.ReactNode }) {
  return <HeaderFrame look="auth">{children}</HeaderFrame>;
}
