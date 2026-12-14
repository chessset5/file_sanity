import time


DROP_RIPPLE: tuple[tuple[str, ...], ...] = (
    ("\u2800", "\u2800", "\u2806", "\u2800", "\u2800"),
    ("\u2800", "\u2806", "\u2836", "\u2806", "\u2800"),
    ("\u2806", "\u2836", "\u28ff", "\u2836", "\u2806"),
    ("\u2836", "\u28ff", "\u2836", "\u28ff", "\u2836"),
    ("\u28ff", "\u2836", "\u2806", "\u2836", "\u28ff"),
    ("\u2836", "\u2806", "\u2800", "\u2806", "\u2836"),
    ("\u2806", "\u2800", "\u2800", "\u2800", "\u2806"),
    ("\u2800", "\u2800", "\u2800", "\u2800", "\u2800"),
)

# Example with 7 cells so the wave travels farther before fading
WIDE_DROP_RIPPLE: tuple[tuple[str, ...], ...] = (
    ("\u2800", "\u2800", "\u2800", "\u2806", "\u2800", "\u2800", "\u2800"),
    ("\u2800", "\u2800", "\u2806", "\u2836", "\u2806", "\u2800", "\u2800"),
    ("\u2800", "\u2806", "\u2836", "\u28ff", "\u2836", "\u2806", "\u2800"),
    ("\u2806", "\u2836", "\u28ff", "\u2836", "\u28ff", "\u2836", "\u2806"),
    ("\u2836", "\u28ff", "\u2836", "\u2806", "\u2836", "\u28ff", "\u2836"),
    ("\u28ff", "\u2836", "\u2806", "\u2800", "\u2806", "\u2836", "\u28ff"),
    ("\u2836", "\u2806", "\u2800", "\u2800", "\u2800", "\u2806", "\u2836"),
    ("\u2806", "\u2800", "\u2800", "\u2800", "\u2800", "\u2800", "\u2806"),
    ("\u2800", "\u2800", "\u2800", "\u2800", "\u2800", "\u2800", "\u2800"),
)


def render_braille_row(step: int, frames: tuple[tuple[str, ...], ...] = DROP_RIPPLE) -> str:
    """Return a multi-cell Braille ripple string for the given step."""
    return "".join(frames[step % len(frames)])


def run_side_by_side(interval: float = 0.25) -> None:
    """Animate 5-cell and 7-cell water-drop ripples side by side until stopped."""
    step = 0
    try:
        while True:
            narrow = render_braille_row(step, DROP_RIPPLE)
            wide = render_braille_row(step, WIDE_DROP_RIPPLE)
            print(f"\rDrop 5: {narrow}   Drop 7: {wide}   (step {step})", end="", flush=True)
            step += 1
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    run_side_by_side(interval=0.25)