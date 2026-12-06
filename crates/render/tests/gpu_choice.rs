//! `SB_GPU` picks which device draws.
#[test]
fn a_gpu_that_is_not_there_is_refused_with_the_list_of_those_that_are() {
    unsafe { std::env::set_var("SB_GPU", "no-such-card-xyz") };
    let err = render::Gpu::headless().err().expect("a missing GPU must be an error");
    assert!(err.contains("SB_GPU=no-such-card-xyz: no such GPU"), "{err}");
    // The first GPU by number works wherever there is one.
    unsafe { std::env::set_var("SB_GPU", "0") };
    if !err.ends_with("none") {
        assert!(render::Gpu::headless().is_ok());
    }
}
