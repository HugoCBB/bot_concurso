import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Empacota so o necessario para rodar, com node_modules podado.
  // Sem isso a imagem carregaria as dependencias de desenvolvimento inteiras.
  output: "standalone",
};

export default nextConfig;
