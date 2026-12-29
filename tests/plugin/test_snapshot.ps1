#Requires -Version 7.0
param([string]$Python = 'python.exe')
$ErrorActionPreference = 'Stop'
$sources = @(
    (Join-Path $PSScriptRoot '..\..\src\plugin\CoachSnapshot.cs')
    (Join-Path $PSScriptRoot 'SnapshotFixture.cs')
)
$refs = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' |
    ForEach-Object { $_.FullName })
$refs += [Newtonsoft.Json.Linq.JObject].Assembly.Location
Add-Type -Path $sources -ReferencedAssemblies $refs -CompilerOptions '/nowarn:1701'
$verify = @'
import json,sys
sys.path.insert(0,sys.argv[1])
import battle_engine as engine
frame=json.load(sys.stdin)
raw={c['id']:c['attributes'] for c in frame['cards']}
assert raw['shop']=={'BuyPrice':3} and raw['missing']=={}
assert raw['active'].keys()==engine._OBSERVED|{'Ammo'}
assert frame['player']['attributes']['Custom_4']==0
assert 'Custom_1' not in frame['player']['attributes']
notes=[]
side=engine.player_side(frame,notes)
cards={c['id']:c for c in side['cards']}
assert not notes and set(cards)=={'active','missing','skill'},notes
assert cards['active']['currentAmmo']==0
assert 'currentAmmo' not in cards['missing'] and not cards['missing']['observed']
assert cards['skill']['overrides']=={'Custom_1':0} and side['attrs']['Custom_4']==0
seen=cards['active']['observed']
assert seen=={k:v for k,v in raw['active'].items() if k!='Ammo'}
assert seen['DamageAmount']==37 and seen['SellPrice']==0
assert all(seen['Quest_'+str(i)]==i for i in range(1,13))
assert all(seen[k]==0 for k in ('DestroyImmunity','CooldownDisabled','ForceUseTargets','ShieldRemoveAmount'))
print('PASS: C# capture -> Python battle packet:',len(seen),'observed fields plus ammo, skill and player counters')
'@
[TheBazaar.SnapshotFixture]::Capture() | & $Python -I -B -X utf8 -c $verify (Join-Path $PSScriptRoot '..\..\src\engine')
if ($LASTEXITCODE -ne 0) { throw 'Snapshot field contract failed' }
