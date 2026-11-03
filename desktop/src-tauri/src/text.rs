//! Shell text in the system language: Chinese for any zh* locale, English otherwise. The page
//! has its own language switch; this covers what the shell itself shows.

use std::sync::OnceLock;

pub fn zh() -> bool {
    static ZH: OnceLock<bool> = OnceLock::new();
    *ZH.get_or_init(|| system_language().is_some_and(|l| l.to_lowercase().starts_with("zh")))
}

#[cfg(target_os = "macos")]
fn system_language() -> Option<String> {
    objc2_foundation::NSLocale::preferredLanguages().firstObject().map(|s| s.to_string())
}

#[cfg(not(target_os = "macos"))]
fn system_language() -> Option<String> {
    std::env::var("LANG").ok()
}

fn pick(zh_text: &'static str, en_text: &'static str) -> &'static str {
    if zh() { zh_text } else { en_text }
}

// Notifications.
pub fn kind(kind: &str) -> &'static str {
    match kind {
        "authorize_delivery" => pick("等你授权发送", "Authorize delivery"),
        "answer_question" => pick("有问题等你回答", "A question for you"),
        "review_output" => pick("成果等你验收", "Output to review"),
        "delivery_blocked" => pick("发送受阻", "Delivery blocked"),
        "check_delivery" => pick("送达待核对", "Check delivery"),
        "handle_input" => pick("反馈等你处理", "Feedback to handle"),
        "waiting_input" => pick("等你补充信息", "Needs your input"),
        "paused" => pick("任务已暂停", "Task paused"),
        _ => pick("有事等你", "Needs you"),
    }
}

pub fn summary(n: usize) -> String {
    if zh() { format!("有 {n} 件新事项等你") } else { format!("{n} new items need you") }
}

// Quit confirmation.
pub fn quit_title() -> &'static str {
    pick("退出 Agent Studio？", "Quit Agent Studio?")
}

pub fn quit_body(running: usize) -> String {
    if zh() {
        format!("还有 {running} 个任务在执行，退出会停止它们。")
    } else if running == 1 {
        "1 task is running. Quitting stops it.".into()
    } else {
        format!("{running} tasks are running. Quitting stops them.")
    }
}

pub fn quit_ok() -> &'static str {
    pick("退出", "Quit")
}

pub fn cancel() -> &'static str {
    pick("取消", "Cancel")
}

// Dialogs.
pub fn add_project_title() -> &'static str {
    pick("添加项目", "Add Project")
}

pub fn pick_destination_title() -> &'static str {
    pick("选择交付文件夹", "Choose Delivery Folder")
}

pub fn default_project_name() -> &'static str {
    pick("我的项目", "My Project")
}

pub fn engine_failed(log: &str) -> String {
    if zh() {
        format!("Agent Studio 的引擎没有启动。\n\n日志：{log}")
    } else {
        format!("The Agent Studio engine did not start.\n\nLog: {log}")
    }
}

pub fn add_failed() -> &'static str {
    pick("这个文件夹没能作为项目打开。", "This folder could not be opened as a project.")
}

// Menu.
pub fn about(name: &str) -> String {
    if zh() { format!("关于 {name}") } else { format!("About {name}") }
}
pub fn settings() -> &'static str { pick("设置…", "Settings…") }
pub fn services() -> &'static str { pick("服务", "Services") }
pub fn hide(name: &str) -> String {
    if zh() { format!("隐藏 {name}") } else { format!("Hide {name}") }
}
pub fn hide_others() -> &'static str { pick("隐藏其他", "Hide Others") }
pub fn show_all() -> &'static str { pick("全部显示", "Show All") }
pub fn quit(name: &str) -> String {
    if zh() { format!("退出 {name}") } else { format!("Quit {name}") }
}
pub fn file() -> &'static str { pick("文件", "File") }
pub fn add_project_menu() -> &'static str { pick("添加项目…", "Add Project…") }
pub fn close_window() -> &'static str { pick("关闭窗口", "Close Window") }
pub fn edit() -> &'static str { pick("编辑", "Edit") }
pub fn undo() -> &'static str { pick("撤销", "Undo") }
pub fn redo() -> &'static str { pick("重做", "Redo") }
pub fn cut() -> &'static str { pick("剪切", "Cut") }
pub fn copy() -> &'static str { pick("拷贝", "Copy") }
pub fn paste() -> &'static str { pick("粘贴", "Paste") }
pub fn select_all() -> &'static str { pick("全选", "Select All") }
pub fn window() -> &'static str { pick("窗口", "Window") }
pub fn minimize() -> &'static str { pick("最小化", "Minimize") }
pub fn zoom() -> &'static str { pick("缩放", "Zoom") }
