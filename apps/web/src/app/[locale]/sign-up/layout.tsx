import { HeaderFrame } from "../../../components/header-frame";

export default function SignUpLayout({ children }: { children: React.ReactNode }) {
  return <HeaderFrame look="auth">{children}</HeaderFrame>;
}
