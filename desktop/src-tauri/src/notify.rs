//! macOS user notifications for the M0 probe.
//!
//! Posts through `UNUserNotificationCenter` with the task ID in `userInfo`, and installs a
//! delegate so a click reaches the shell with that ID. The delegate is retained for the life of
//! the process because the center keeps only a weak reference.

use std::sync::{Mutex, OnceLock};

use block2::RcBlock;
use objc2::rc::Retained;
use objc2::runtime::{Bool, NSObject, NSObjectProtocol, ProtocolObject};
use objc2::{define_class, msg_send, AnyThread};
use objc2_foundation::{NSDictionary, NSError, NSString};
use objc2_user_notifications::{
    UNAuthorizationOptions, UNMutableNotificationContent, UNNotification,
    UNNotificationPresentationOptions, UNNotificationRequest, UNNotificationResponse,
    UNNotificationSound, UNUserNotificationCenter, UNUserNotificationCenterDelegate,
};

type ClickHandler = Box<dyn Fn(String) + Send + Sync>;

static ON_CLICK: OnceLock<ClickHandler> = OnceLock::new();
static DELEGATE: OnceLock<Mutex<Retained<Delegate>>> = OnceLock::new();
static LOG: OnceLock<Box<dyn Fn(String) + Send + Sync>> = OnceLock::new();

const TASK_KEY: &str = "task_id";

fn log(line: String) {
    if let Some(f) = LOG.get() {
        f(line);
    }
}

define_class!(
    // SAFETY: NSObject has no subclassing requirements and Delegate does not implement Drop.
    #[unsafe(super(NSObject))]
    #[name = "AgentStudioNotificationDelegate"]
    struct Delegate;

    unsafe impl NSObjectProtocol for Delegate {}

    unsafe impl UNUserNotificationCenterDelegate for Delegate {
        // Show banners even while the app is frontmost; the probe needs to see them.
        #[unsafe(method(userNotificationCenter:willPresentNotification:withCompletionHandler:))]
        fn will_present(
            &self,
            _center: &UNUserNotificationCenter,
            _notification: &UNNotification,
            handler: &block2::DynBlock<dyn Fn(UNNotificationPresentationOptions)>,
        ) {
            log("willPresentNotification".into());
            handler.call((UNNotificationPresentationOptions::Banner
                | UNNotificationPresentationOptions::List
                | UNNotificationPresentationOptions::Sound,));
        }

        #[unsafe(method(userNotificationCenter:didReceiveNotificationResponse:withCompletionHandler:))]
        fn did_receive(
            &self,
            _center: &UNUserNotificationCenter,
            response: &UNNotificationResponse,
            handler: &block2::DynBlock<dyn Fn()>,
        ) {
            log("didReceiveNotificationResponse".into());
            let info = response.notification().request().content().userInfo();
            let key = NSString::from_str(TASK_KEY);
            let task = info
                .objectForKey(&key)
                .and_then(|v| v.downcast::<NSString>().ok())
                .map(|s| s.to_string());
            log(format!("notification clicked: action={} task={task:?}", response.actionIdentifier()));
            if let (Some(task), Some(f)) = (task, ON_CLICK.get()) {
                f(task);
            }
            handler.call(());
        }
    }
);

impl Delegate {
    fn new() -> Retained<Self> {
        let this = Self::alloc().set_ivars(());
        unsafe { msg_send![super(this), init] }
    }
}

/// Installs the click delegate and asks for permission once. Call on the main thread after launch.
pub fn init(
    on_click: impl Fn(String) + Send + Sync + 'static,
    logger: impl Fn(String) + Send + Sync + 'static,
) {
    let _ = LOG.set(Box::new(logger));
    let _ = ON_CLICK.set(Box::new(on_click));
    let center = UNUserNotificationCenter::currentNotificationCenter();
    let delegate = Delegate::new();
    center.setDelegate(Some(ProtocolObject::from_ref(&*delegate)));
    let responds: bool = unsafe {
        msg_send![&*delegate, respondsToSelector: objc2::sel!(userNotificationCenter:didReceiveNotificationResponse:withCompletionHandler:)]
    };
    let attached = center.delegate().is_some();
    log(format!("delegate attached={attached} respondsToDidReceive={responds} main_thread={}",
        objc2_foundation::NSThread::isMainThread_class()));
    let _ = DELEGATE.set(Mutex::new(delegate));
    let done = RcBlock::new(|granted: Bool, error: *mut NSError| {
        let error = unsafe { error.as_ref() }.map(|e| format!("{} ({})", e.localizedDescription(), e.code()));
        log(format!("authorization granted={} error={error:?}", granted.as_bool()));
    });
    center.requestAuthorizationWithOptions_completionHandler(
        UNAuthorizationOptions::Alert | UNAuthorizationOptions::Sound,
        &done,
    );
}

/// Posts one notification. `id` dedupes: a repeated ID replaces the earlier banner.
pub fn post(id: &str, title: &str, body: &str, task_id: &str) {
    let content = UNMutableNotificationContent::new();
    content.setTitle(&NSString::from_str(title));
    content.setBody(&NSString::from_str(body));
    content.setSound(Some(&UNNotificationSound::defaultSound()));
    let key = NSString::from_str(TASK_KEY);
    let value = NSString::from_str(task_id);
    let info = NSDictionary::<NSString, NSString>::from_slices(&[&*key], &[&*value]);
    // SAFETY: userInfo holds property-list values only (strings).
    unsafe { content.setUserInfo(info.cast_unchecked::<objc2::runtime::AnyObject, objc2::runtime::AnyObject>()) };
    let request = UNNotificationRequest::requestWithIdentifier_content_trigger(
        &NSString::from_str(id),
        &content,
        None,
    );
    let id = id.to_string();
    let done = RcBlock::new(move |error: *mut NSError| {
        let error = unsafe { error.as_ref() }.map(|e| format!("{} ({})", e.localizedDescription(), e.code()));
        log(format!("posted id={id} error={error:?}"));
    });
    UNUserNotificationCenter::currentNotificationCenter()
        .addNotificationRequest_withCompletionHandler(&request, Some(&done));
}

