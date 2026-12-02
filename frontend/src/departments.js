import { Cpu, Users, Factory, Package, Sparkles } from "lucide-react";

// `id` must match the folder / department names used by the backend
export const DEPARTMENTS = [
  {
    id: "IT", label: "IT", icon: Cpu, color: "#0b6fb8",
    description: "Laptops, VPN, email, access, software & IT policies",
    samples: ["How do I reset my VPN password?", "Who do I contact for IT support?"],
  },
  {
    id: "HR", label: "HR", icon: Users, color: "#e31e24",
    description: "Leave, attendance, payroll, joining & HR policies",
    samples: ["How many days of sick leave do we get?", "What is the notice period?"],
  },
  {
    id: "Plant_Quantity", label: "Plant Quantity", icon: Factory, color: "#f7941d",
    description: "Plant-wise production, output, capacity & stock",
    samples: ["What was the total output at the Pune plant?", "Which plant produced the most in October?"],
  },
  {
    id: "Product", label: "Product", icon: Package, color: "#1a9e6f",
    description: "CPVC / uPVC pipes, fittings, specs, prices & warranty",
    samples: ["What is the price of CP-100?", "What warranty do our pumps carry?"],
  },
];

export const AUTO = {
  id: null, label: "All departments", icon: Sparkles, color: "#6b4fd8",
  description: "Let APL-AI pick the right department automatically",
};

export const findDept = (id) => DEPARTMENTS.find((d) => d.id === id) || AUTO;
