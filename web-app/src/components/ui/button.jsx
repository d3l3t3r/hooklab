import { Slot } from "@radix-ui/react-slot"
import { cva } from "class-variance-authority"
import { cn } from "../../lib/utils"

const buttonVariants = cva(
  "inline-flex items-center justify-center rounded-full border border-primary px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-primary disabled:pointer-events-none disabled:opacity-50",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground hover:bg-[#e8d49a]",
        outline: "bg-transparent text-foreground hover:bg-secondary",
      },
    },
    defaultVariants: { variant: "default" },
  },
)

export function Button({ asChild = false, className, variant, ...props }) {
  const Component = asChild ? Slot : "button"
  return <Component className={cn(buttonVariants({ variant }), className)} {...props} />
}
