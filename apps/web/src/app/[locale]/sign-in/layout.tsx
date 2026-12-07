import { HeaderFrame } from "../../../components/header-frame";

export default function SignInLayout({ children }: { children: React.ReactNode }) {
  return <HeaderFrame look="auth">{children}</HeaderFrame>;
}
