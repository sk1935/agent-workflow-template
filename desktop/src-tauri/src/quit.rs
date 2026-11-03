//! Cmd-Q confirmation on macOS.
//!
//! tao's app delegate does not implement `applicationShouldTerminate:`, so AppKit terminates at
//! once and the shell never gets to ask. This adds the method to tao's delegate class. With work
//! running it shows a native alert (the standard pattern for this delegate method) and returns
//! terminate-now or cancel. Logout and shutdown go through the same path.

use std::sync::OnceLock;

use objc2::rc::Retained;
use objc2::runtime::{AnyClass, AnyObject, Imp, Sel};
use objc2::{msg_send, sel};
use objc2_foundation::NSString;

struct Hooks {
    running: Box<dyn Fn() -> usize + Send + Sync>,
    before_exit: Box<dyn Fn() + Send + Sync>,
    log: Box<dyn Fn(String) + Send + Sync>,
}

static HOOKS: OnceLock<Hooks> = OnceLock::new();

const TERMINATE_CANCEL: usize = 0;
const TERMINATE_NOW: usize = 1;
const FIRST_BUTTON: isize = 1000;

fn confirm(running: usize) -> bool {
    let Some(cls) = AnyClass::get(c"NSAlert") else { return true };
    unsafe {
        let alert: Retained<AnyObject> = msg_send![cls, new];
        let title = NSString::from_str(crate::text::quit_title());
        let text = NSString::from_str(&crate::text::quit_body(running));
        let _: () = msg_send![&*alert, setMessageText: &*title];
        let _: () = msg_send![&*alert, setInformativeText: &*text];
        let _: *mut AnyObject = msg_send![&*alert, addButtonWithTitle: &*NSString::from_str(crate::text::quit_ok())];
        let _: *mut AnyObject = msg_send![&*alert, addButtonWithTitle: &*NSString::from_str(crate::text::cancel())];
        let answer: isize = msg_send![&*alert, runModal];
        answer == FIRST_BUTTON
    }
}

unsafe extern "C-unwind" fn should_terminate(_: &AnyObject, _: Sel, _: &AnyObject) -> usize {
    let Some(h) = HOOKS.get() else { return TERMINATE_NOW };
    let running = (h.running)();
    (h.log)(format!("terminate requested, running={running}"));
    if running > 0 {
        let quit = confirm(running);
        (h.log)(format!("confirm answered quit={quit}"));
        if !quit {
            return TERMINATE_CANCEL;
        }
    }
    (h.log)("terminating".into());
    (h.before_exit)();
    TERMINATE_NOW
}

/// Installs the hook. Returns whether the method was added to tao's delegate class.
pub fn install(
    running: impl Fn() -> usize + Send + Sync + 'static,
    before_exit: impl Fn() + Send + Sync + 'static,
    log: impl Fn(String) + Send + Sync + 'static,
) -> bool {
    let _ = HOOKS.set(Hooks {
        running: Box::new(running),
        before_exit: Box::new(before_exit),
        log: Box::new(log),
    });
    let Some(class) = AnyClass::get(c"TaoAppDelegateParent") else { return false };
    let imp: unsafe extern "C-unwind" fn(&AnyObject, Sel, &AnyObject) -> usize = should_terminate;
    unsafe {
        objc2::ffi::class_addMethod(
            class as *const AnyClass as *mut AnyClass,
            sel!(applicationShouldTerminate:),
            std::mem::transmute::<unsafe extern "C-unwind" fn(&AnyObject, Sel, &AnyObject) -> usize, Imp>(imp),
            c"Q@:@".as_ptr(),
        )
    }
    .as_bool()
}
