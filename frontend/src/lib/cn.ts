import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

/** Joins class names; later Tailwind classes override earlier ones (e.g. a caller's `p-0` beats `p-5`). */
export function cn(...classes: ClassValue[]): string {
  return twMerge(clsx(classes));
}
