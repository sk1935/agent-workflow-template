//! macOS user notifications through `UNUserNotificationCenter`.
//!
//! Each notification carries its project and task in `userInfo`; a click reaches the shell with
//! both. While the main window is in front, a new notification goes only to Notification Center
//! (no banner, no sound). The delegate is retained for the life of the process because the
//! center keeps only a weak reference.

use std::sync::{Mutex, OnceLock};

use block2::RcBlock;
use objc2::rc::Retained;
use objc2::runtime::{AnyObject, Bool, NSObject, NSObjectProtocol, ProtocolObject};
use objc2::{define_class, msg_send, AnyThread};
use objc2_foundation::{NSArray, NSBundle, NSDictionary, NSError, NSString};
use objc2_user_notifications::{
    UNAuthorizationOptions, UNMutableNotificationContent, UNNotification,
    UNNotificationPresentationOptions, UNNotificationRequest, UNNotificationResponse,
    UNNotificationSound, UNUserNotificationCenter, UNUserNotificationCenterDelegate,
};

use crate::settings::log;

type ClickHandler = Box<dyn Fn(String, String) + Send + Sync>;
type InFront = Box<dyn Fn() -> bool + Send + Sync>;

static ON_CLICK: OnceLock<ClickHandler> = OnceLock::new();
static IN_FRONT: OnceLock<InFront> = OnceLock::new();
static DELEGATE: OnceLock<Mutex<Retained<Delegate>>> = OnceLock::new();

const PROJECT_KEY: &str = "project";
const TASK_KEY: &str = "task_id";

fn info_string(info: &NSDictionary<AnyObject, AnyObject>, key: &str) -> Option<String> {
    let key = NSString::from_str(key);
    info.objectForKey(&key).and_then(|v| v.downcast::<NSString>().ok()).map(|s| s.to_string())
}

define_class!(
    // SAFETY: NSObject has no subclassing requirements and Delegate does not implement Drop.
    #[unsafe(super(NSObject))]
    #[name = "AgentStudioNotificationDelegate"]
    struct Delegate;

    unsafe impl NSObjectProtocol for Delegate {}

    unsafe impl UNUserNotificationCenterDelegate for Delegate {
        // Called only while the app is active. With the window in front the inbox already shows
        // the item, so it goes to Notification Center quietly; with the window hidden, banner.
        #[unsafe(method(userNotificationCenter:willPresentNotification:withCompletionHandler:))]
        fn will_present(
            &self,
            _center: &UNUserNotificationCenter,
            _notification: &UNNotification,
            handler: &block2::DynBlock<dyn Fn(UNNotificationPresentationOptions)>,
        ) {
            let quiet = IN_FRONT.get().is_some_and(|f| f());
            handler.call((if quiet {
                UNNotificationPresentationOptions::List
            } else {
                UNNotificationPresentationOptions::Banner
                    | UNNotificationPresentationOptions::List
                    | UNNotificationPresentationOptions::Sound
            },));
        }

        #[unsafe(method(userNotificationCenter:didReceiveNotificationResponse:withCompletionHandler:))]
        fn did_receive(
            &self,
            _center: &UNUserNotificationCenter,
            response: &UNNotificationResponse,
            handler: &block2::DynBlock<dyn Fn()>,
        ) {
            let info = response.notification().request().content().userInfo();
            let project = info_string(&info, PROJECT_KEY).unwrap_or_default();
            let task = info_string(&info, TASK_KEY).unwrap_or_default();
            log(format!("notification clicked: project={project} task={task}"));
            if let Some(f) = ON_CLICK.get() {
                f(project, task);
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

/// The notification center needs a real app bundle; `cargo run` binaries have none.
pub fn available() -> bool {
    NSBundle::mainBundle().bundleIdentifier().is_some()
}

/// Installs the click delegate and asks for permission once. Call on the main thread.
pub fn init(
    on_click: impl Fn(String, String) + Send + Sync + 'static,
    in_front: impl Fn() -> bool + Send + Sync + 'static,
) {
    let _ = ON_CLICK.set(Box::new(on_click));
    let _ = IN_FRONT.set(Box::new(in_front));
    let center = UNUserNotificationCenter::currentNotificationCenter();
    let delegate = Delegate::new();
    center.setDelegate(Some(ProtocolObject::from_ref(&*delegate)));
    let _ = DELEGATE.set(Mutex::new(delegate));
    let done = RcBlock::new(|granted: Bool, error: *mut NSError| {
        let error = unsafe { error.as_ref() }.map(|e| format!("{} ({})", e.localizedDescription(), e.code()));
        log(format!("notification permission granted={} error={error:?}", granted.as_bool()));
    });
    center.requestAuthorizationWithOptions_completionHandler(
        // Badge too: macOS shows the Dock badge only when the app may badge its icon.
        UNAuthorizationOptions::Alert | UNAuthorizationOptions::Sound | UNAuthorizationOptions::Badge,
        &done,
    );
}

/// Posts one notification. A repeated `id` replaces the earlier one.
pub fn post(id: &str, title: &str, subtitle: Option<&str>, body: &str, project: &str, task: &str) {
    let content = UNMutableNotificationContent::new();
    content.setTitle(&NSString::from_str(title));
    if let Some(subtitle) = subtitle {
        content.setSubtitle(&NSString::from_str(subtitle));
    }
    content.setBody(&NSString::from_str(body));
    content.setSound(Some(&UNNotificationSound::defaultSound()));
    let keys = [NSString::from_str(PROJECT_KEY), NSString::from_str(TASK_KEY)];
    let values = [NSString::from_str(project), NSString::from_str(task)];
    let info = NSDictionary::<NSString, NSString>::from_slices(&[&*keys[0], &*keys[1]], &[&*values[0], &*values[1]]);
    // SAFETY: userInfo holds property-list values only (strings).
    unsafe { content.setUserInfo(info.cast_unchecked::<AnyObject, AnyObject>()) };
    let request = UNNotificationRequest::requestWithIdentifier_content_trigger(&NSString::from_str(id), &content, None);
    let id = id.to_string();
    let done = RcBlock::new(move |error: *mut NSError| {
        if let Some(e) = unsafe { error.as_ref() } {
            log(format!("notification {id} failed: {} ({})", e.localizedDescription(), e.code()));
        }
    });
    UNUserNotificationCenter::currentNotificationCenter().addNotificationRequest_withCompletionHandler(&request, Some(&done));
}

/// Takes resolved items out of Notification Center.
pub fn remove(ids: &[String]) {
    if ids.is_empty() {
        return;
    }
    let ids: Vec<Retained<NSString>> = ids.iter().map(|s| NSString::from_str(s)).collect();
    let array = NSArray::from_retained_slice(&ids);
    UNUserNotificationCenter::currentNotificationCenter().removeDeliveredNotificationsWithIdentifiers(&array);
}
