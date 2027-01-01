// AppKit and UIKit use the same compiled screen and handlers.
#import <TargetConditionals.h>
#if TARGET_OS_IOS
#import <UIKit/UIKit.h>
#else
#import <Cocoa/Cocoa.h>
#endif
using namespace namak;
static NSString *ns(const Str& value){
    return [[NSString alloc] initWithBytes:value.data() length:value.size() encoding:NSUTF8StringEncoding];
}
static bool testing(){
    return [NSProcessInfo.processInfo.arguments containsObject:@"--self-test"];
}
static void loadViewState(){
    NSString *s=testing()?@"":[NSUserDefaults.standardUserDefaults stringForKey:@"view"];
    draw(s?Str(s.UTF8String):Str());
}
static void selectControl(NSInteger tag){
    press((size_t)tag);
    if(!testing())[NSUserDefaults.standardUserDefaults setObject:ns(state) forKey:@"view"];
}
#if TARGET_OS_IOS
@interface Screen : UIViewController
@property(nonatomic,strong) UIStackView *stack;
@end
@implementation Screen
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor=[UIColor colorWithRed:.965 green:.961 blue:.925 alpha:1];
    UIScrollView *scroll=[UIScrollView new];
    scroll.translatesAutoresizingMaskIntoConstraints=NO;
    [self.view addSubview:scroll];
    UIStackView *stack=[UIStackView new];self.stack=stack;
    stack.axis=UILayoutConstraintAxisVertical;stack.spacing=14;
    stack.translatesAutoresizingMaskIntoConstraints=NO;
    [scroll addSubview:stack];
    UILayoutGuide *safe=self.view.safeAreaLayoutGuide;
    UILayoutGuide *content=scroll.contentLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [scroll.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [scroll.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [scroll.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [scroll.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [stack.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:24],
        [stack.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-24],
        [stack.topAnchor constraintEqualToAnchor:content.topAnchor constant:22],
        [stack.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-24],
        [stack.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor constant:-48]]];
    loadViewState();
    [self refresh];
}
- (void)clicked:(UIButton*)sender {
    selectControl(sender.tag);
    [self refresh];
}
- (void)caption:(NSString*)text size:(CGFloat)size {
    UILabel *v=[UILabel new];v.text=text;v.numberOfLines=0;
    v.font=[UIFont systemFontOfSize:size weight:size>20?UIFontWeightSemibold:UIFontWeightRegular];
    v.textColor=[UIColor colorWithRed:.094 green:.243 blue:.21 alpha:1];
    [self.stack addArrangedSubview:v];
}
- (void)refresh {
    for(UIView *v in self.stack.arrangedSubviews)[v removeFromSuperview];
    [self caption:ns(appTitle) size:22];
    for(size_t i=0;i<controls.size();i++){
        const auto& c=controls[i];
        if(c.action){
            UIButton *b=[UIButton buttonWithType:UIButtonTypeSystem];
            [b setTitle:ns(c.text) forState:UIControlStateNormal];b.tag=i;
            b.backgroundColor=c.kind=="action"?[UIColor colorWithRed:.85 green:.98 blue:.51 alpha:1]:
                [UIColor colorWithRed:.90 green:.92 blue:.87 alpha:1];
            [b setTitleColor:[UIColor colorWithRed:.094 green:.243 blue:.21 alpha:1] forState:UIControlStateNormal];
            b.layer.cornerRadius=16;b.titleLabel.font=[UIFont boldSystemFontOfSize:17];
            [b.heightAnchor constraintEqualToConstant:55].active=YES;
            [b addTarget:self action:@selector(clicked:) forControlEvents:UIControlEventTouchUpInside];
            [self.stack addArrangedSubview:b];
        }else if(c.kind=="progress"){
            UIProgressView *p=[UIProgressView new];p.progress=std::stoi(c.text)/100.f;
            p.progressTintColor=[UIColor colorWithRed:.12 green:.36 blue:.27 alpha:1];
            [self.stack addArrangedSubview:p];
        }else{
            [self caption:ns(c.text) size:c.kind=="metric"?66:(c.kind=="title"?30:17)];
            if(c.kind=="metric")[self caption:ns(c.detail) size:17];
        }
    }
}
@end
@interface Delegate : UIResponder<UIApplicationDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation Delegate
- (BOOL)application:(UIApplication*)app didFinishLaunchingWithOptions:(NSDictionary*)options{
    self.window=[[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    Screen *screen=[Screen new];self.window.rootViewController=screen;
    [self.window makeKeyAndVisible];
    if(testing()){
        dispatch_async(dispatch_get_main_queue(),^{
            for(UIView *v in screen.stack.arrangedSubviews){
                if([v isKindOfClass:UIButton.class]){
                    [(UIButton*)v sendActionsForControlEvents:UIControlEventTouchUpInside];break;
                }
            }
            NSString *path=[NSHomeDirectory() stringByAppendingPathComponent:@"Documents/test-result.txt"];
            [ns(state) writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:nil];
        });
    }
    return YES;
}
@end
int main(int argc,char**argv){
    @autoreleasepool{return UIApplicationMain(argc,argv,nil,NSStringFromClass(Delegate.class));}
}
#else
@interface Delegate : NSObject<NSApplicationDelegate>
@property(nonatomic,strong) NSWindow *window;
@property(nonatomic,strong) NSStackView *stack;
@end
@implementation Delegate
- (void)clicked:(NSButton*)button {
    selectControl(button.tag);
    [self refresh];
}
- (void)caption:(NSString*)s size:(CGFloat)size {
    NSTextField *label=[NSTextField wrappingLabelWithString:s];
    label.font=[NSFont systemFontOfSize:size weight:size>20?NSFontWeightSemibold:NSFontWeightRegular];
    label.alignment=NSTextAlignmentCenter;
    [label.widthAnchor constraintEqualToConstant:370].active=YES;
    [self.stack addArrangedSubview:label];
}
- (void)refresh{
    for(NSView *item in self.stack.arrangedSubviews){
        [self.stack removeArrangedSubview:item];[item removeFromSuperview];
    }
    for(size_t i=0;i<controls.size();++i){
        const auto& c=controls[i];
        if(c.action){
            NSButton *b=[NSButton buttonWithTitle:ns(c.text) target:self action:@selector(clicked:)];
            b.tag=i;
            b.controlSize=NSControlSizeLarge;
            if(c.kind=="action")b.keyEquivalent=@"\r";
            [b.widthAnchor constraintEqualToConstant:354].active=YES;
            [self.stack addArrangedSubview:b];
        }else if(c.kind=="progress"){
            NSProgressIndicator *p=[NSProgressIndicator new];p.indeterminate=NO;
            p.style=NSProgressIndicatorStyleBar;p.maxValue=100;p.doubleValue=std::stoi(c.text);
            [p.widthAnchor constraintEqualToConstant:340].active=YES;
            [self.stack addArrangedSubview:p];
        }else{
            [self caption:ns(c.text) size:c.kind=="metric"?60:(c.kind=="title"?28:16)];
            if(c.kind=="metric")[self caption:ns(c.detail) size:16];
        }
    }
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication*)sender{return YES;}
- (void)applicationDidFinishLaunching:(NSNotification*)notification{
    self.window=[[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,440,580)
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskMiniaturizable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.releasedWhenClosed=NO;
    self.window.title=ns(appTitle);
    NSScrollView *scroll=[[NSScrollView alloc] initWithFrame:self.window.contentView.bounds];
    scroll.hasVerticalScroller=YES;scroll.autohidesScrollers=YES;
    NSStackView *stack=[NSStackView new];self.stack=stack;
    stack.orientation=NSUserInterfaceLayoutOrientationVertical;
    stack.alignment=NSLayoutAttributeCenterX;stack.spacing=14;
    stack.edgeInsets=NSEdgeInsetsMake(24,12,24,12);
    stack.translatesAutoresizingMaskIntoConstraints=NO;
    scroll.documentView=stack;
    [stack.widthAnchor constraintEqualToAnchor:scroll.contentView.widthAnchor].active=YES;
    [stack.topAnchor constraintEqualToAnchor:scroll.contentView.topAnchor].active=YES;
    [stack.leadingAnchor constraintEqualToAnchor:scroll.contentView.leadingAnchor].active=YES;
    self.window.contentView=scroll;
    loadViewState();[self refresh];
    [self.window center];[self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    if(testing()){
        for(NSView *v in stack.arrangedSubviews)if([v isKindOfClass:NSButton.class]){
            [(NSButton*)v performClick:nil];break;
        }
        printf("%s\n",state.c_str());fflush(stdout);exit(0);
    }
}
@end
int main(){
    @autoreleasepool{
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        static Delegate *delegate;
        delegate=[Delegate new];NSApp.delegate=delegate;
        [NSApp run];
    }
    return 0;
}
#endif
