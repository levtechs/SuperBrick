//! The renderer lets go of its GPU device after a quiet spell, so a long-running `sb mcp`
//! does not hold GPU memory that render jobs on a shared machine need.
use std::time::{Duration, Instant};

#[test]
fn the_renderer_lets_go_of_the_gpu_when_idle_and_comes_back_when_asked() {
    // Its own test binary, so setting the variable before first use affects nothing else.
    unsafe { std::env::set_var("SB_GPU_IDLE", "1") };
    let svc = match ops::shots::service() {
        Ok(s) => s,
        Err(e) => {
            eprintln!("no GPU here, skipping: {e}");
            return;
        }
    };
    assert!(ops::shots::service_is_warm());
    // Held by a caller: never released, however long it waits.
    std::thread::sleep(Duration::from_millis(2600));
    assert!(ops::shots::service_is_warm(), "released while still in use");
    drop(svc);
    let t = Instant::now();
    while ops::shots::service_is_warm() && t.elapsed() < Duration::from_secs(10) {
        std::thread::sleep(Duration::from_millis(200));
    }
    assert!(!ops::shots::service_is_warm(), "still holding the GPU after the idle time");
    // The next picture sets it up again.
    assert!(ops::shots::service().is_ok());
    assert!(ops::shots::service_is_warm());
}
