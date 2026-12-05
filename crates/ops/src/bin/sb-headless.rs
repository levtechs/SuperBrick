//! `sb` without the window, for Linux servers and agents: the command line and the MCP server
//! (`sb mcp`). The Linux release installs this binary as `sb`; on a Mac the app's `sb` does the same.
fn main() {
    let argv: Vec<String> = std::env::args().skip(1).collect();
    if !ops::front::handles(&argv) {
        eprintln!(
            "SuperBrick (headless): sb mcp --user NAME | sb setup [--library] | sb PROJECT.sb --user NAME <tool> '<json>' | sb --new NAME.sb --user NAME"
        );
        std::process::exit(2);
    }
    std::process::exit(ops::front::run(&argv));
}
