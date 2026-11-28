# Editor and agent workflow

## Language

**File reference**

A file path for an agent prompt, optionally followed by a one-based line location. The path is relative to the directory Neovim was launched from for files inside that directory and absolute for files outside it. A file reference can point to the whole file (`src/main.rs`), a single line (`src/main.rs:12`), or an inclusive range (`src/main.rs:12-18`).
