import { AuthFrame } from "../../../components/auth-frame";

export default function HomeLayout({ children }: { children: React.ReactNode }) {
  return <AuthFrame>{children}</AuthFrame>;
}
