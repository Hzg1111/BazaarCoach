#Requires -Version 7.0
# Run in a fresh Windows pwsh. Uses only a disposable directory and test child.
param([string]$Python = 'python.exe')
$ErrorActionPreference = 'Stop'
$executable = (Get-Command -Name $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$sources = @(
    (Join-Path $PSScriptRoot '..\..\src\plugin\RuntimePaths.cs')
    (Join-Path $PSScriptRoot '..\..\src\plugin\PveTransport.cs')
    (Join-Path $PSScriptRoot '..\..\src\plugin\PveView.cs')
    (Join-Path $PSScriptRoot '..\..\src\plugin\ReportPage.cs')
    (Join-Path $PSScriptRoot '..\..\src\plugin\BoardPages.cs')
    (Join-Path $PSScriptRoot '..\..\src\plugin\BoardLayout.cs')
    (Join-Path $PSScriptRoot 'PveTransportTests.cs')
)
$refs = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' |
    ForEach-Object { $_.FullName })
$refs += [Newtonsoft.Json.Linq.JObject].Assembly.Location
Add-Type -Path $sources -ReferencedAssemblies $refs -CompilerOptions '/nowarn:1701'
$fixture = @'
import ctypes, json, os, sys, time
from pathlib import Path
assert sys.argv[1:3] == ['--stdio', '--session'] and len(sys.argv[3]) == 32
assert sys.flags.utf8_mode and sys.flags.ignore_environment and sys.flags.no_user_site
assert sys.flags.dont_write_bytecode
assert Path.cwd() == Path(__file__).parent
assert not ctypes.windll.kernel32.GetConsoleWindow()
def publish(status, **data):
    print(json.dumps(dict(status=status, pid=os.getpid(), **data), ensure_ascii=False))
def record(line):
    with open('events.txt', 'a', encoding='utf8') as f:
        print(line, file=f)
record('start')
print('test' * 65536, file=sys.stderr)
publish('info', key='事件42', session=sys.argv[3], snapshot=os.environ['BAZAARCOACH_SNAPSHOT'])
for line in sys.stdin:
    command = line.strip()
    record(command)
    if command == 'stop':
        break
    if command == 'refresh crash':
        os._exit(23)
    if command == 'refresh invalid':
        print('not a JSON object')
    if command == 'refresh 事件42':
        publish('ready', key='事件42', message='三只野怪')
    if command == 'refresh 事件42 3250 4':
        publish('ready', key='事件42', targetHp=3250, targetRequest=4, mode='formation',
                reportId=2, showMessage=True, rows=[dict(index=1, reasonCode='uncertain')])
    if command.startswith('refresh 事件42 limit='):
        publish('ready', key='事件42', limit=int(command.split('=')[1]))
    if command == 'refresh 事件42 review=7:3':
        publish('ready', key='事件42', reportId=8, focus=3)
    if command == 'refresh slow':
        publish('running')
        time.sleep(.7)
'@
[PveTransportTests]::Run($fixture, $executable)
