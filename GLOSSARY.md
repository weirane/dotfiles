# Editor and agent workflow

## Language

**File reference**

A file path and a one-based line location for an agent prompt. The path is relative to the directory Neovim was launched from for files inside that directory and absolute for files outside it. A file reference takes the form `src/main.rs:12` for one line or `src/main.rs:12-18` for an inclusive range.
