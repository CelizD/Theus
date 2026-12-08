import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Vorantheus Autopilot — Dashboard Planificador",
  description: "Revisión de diagnósticos, evidencia doble y aprobación humana de WorkOrders.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es">
      <body>{children}</body>
    </html>
  );
}
