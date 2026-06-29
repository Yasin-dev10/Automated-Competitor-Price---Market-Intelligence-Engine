import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}", "./lib/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#172026",
        mist: "#f5f7f8",
        line: "#dbe2e7",
        teal: "#0f766e",
        amber: "#b7791f",
        rose: "#b91c1c"
      }
    }
  },
  plugins: []
};

export default config;
