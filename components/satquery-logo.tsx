import { Earth } from "lucide-react";

/** SatQuery mark: a globe in the brand green (used on the sign-in card and in the top bar). */
export default function SatQueryLogo({ size = 28 }: { size?: number }) {
  return (
    <span className="sq-logo" style={{ width: size, height: size }} aria-hidden="true">
      <Earth size={Math.round(size * 0.72)} strokeWidth={2} />
    </span>
  );
}
