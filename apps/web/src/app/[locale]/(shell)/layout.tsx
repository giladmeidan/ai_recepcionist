import { HeaderFrame } from "../../../components/header-frame";

export default function HomeLayout({ children }: { children: React.ReactNode }) {
  return <HeaderFrame>{children}</HeaderFrame>;
}
