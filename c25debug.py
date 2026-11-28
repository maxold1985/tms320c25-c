"""Prepare System21 C67 warm-injection debugger scripts for MAME.

Native .dbg loads images into explicit device address spaces. Register setup
uses a separate Lua helper to avoid focus changing execution context.
"""
import argparse
import json
import sys
from pathlib import Path
from c25cc import CompileError
from c25mame import read_symbols

PREFIX = "namcos21dsp_c67:"
ROLES = {"master": (0x8000,0xbfff,0x9000,0xefff,55),
         "slave": (0x8000,0x8fff,0x0200,0x03ff,6)}

def quoted(path):
    s = Path(path).resolve().as_posix()
    if any(c in s for c in ('"', '\n', '\r')):
        raise CompileError("unsupported debugger filename")
    return '"'+s+'"'

def prepare(root, output, host_endian=sys.byteorder):
    root,output = Path(root).resolve(),Path(output).resolve()
    images = []
    results = []
    for role,last,tag in (("master",0x10efff,"maincpu"),("slave",0x13dfff,"slave")):
        p = root/"m68k"/(role+".bin")
        b = p.read_bytes()
        if len(b)<4 or len(b)%2 or 0x100000+len(b)-1>last or b[:4]!=bytes.fromhex("46fc2700"):
            raise CompileError("invalid M68000 RAM image: "+str(p))
        images.append(("load",p,0x100000,tag,len(b),b))
    for role,(pl,ph,dl,dh,expected) in ROLES.items():
        folder = root/"build"/role
        m = json.loads((folder/"manifest.json").read_text())
        if (m["profile"],m["word_bits"],m["byte_order"],m["entry"]) != ("namco-system21-c67-"+role,16,"big",pl):
            raise CompileError("wrong DSP profile or entry: "+role)
        symbols = read_symbols(folder/"program.map")
        if symbols.get(("P","_start")) != pl:
            raise CompileError("wrong DSP startup symbol")
        tag = PREFIX+("dspmaster" if role=="master" else "dspslave0")
        for name,lo,hi,cmd in (("program",pl,ph,"load"),("data",dl,dh,"loadd")):
            part = m[name]
            if part["file"] != name+".bin" or part["base"] != lo:
                raise CompileError("expected default DSP layout: "+role+" "+name)
            b = (folder/part["file"]).read_bytes()
            words = part["words"]
            if not 0 < words <= hi-lo+1 or len(b)!=words*2:
                raise CompileError("invalid DSP image size")
            # MAME execute_load reads native host u16 for addr_shift=-1.
            if host_endian=="little":
                b = bytes(v for i in range(0,len(b),2) for v in (b[i+1],b[i]))
            p = output/(role+"_"+name+".native.bin")
            images.append((cmd,p,lo,tag,words,b))
        addr = symbols.get(("D","smoke_result"))
        if addr is None or not dl <= addr < dl+m["data"]["words"]:
            raise CompileError("missing DSP smoke_result")
        results.append((tag,addr,expected))
    output.mkdir(parents=True,exist_ok=True)
    commands = []
    for cmd,p,base,tag,length,b in images:
        if cmd=="loadd" or tag.startswith(PREFIX):
            p.write_bytes(b)
        commands.append(f"{cmd} {quoted(p)},{base:x}:{tag},{length:x}")
    # Explicit address space tags: no dependency on visible CPU.
    commands += ["do maincpu.w@90fff0=0","do maincpu.w@90fff2=0",
                 "do maincpu.w@20ffe0=0",
                 "observe maincpu,slave,"+PREFIX+"dspmaster,"+PREFIX+"dspslave0",
                 "print maincpu.w@100000,slave.w@100000",
                 "print "+PREFIX+"dspmaster.pw@8000,"+PREFIX+"dspslave0.pw@8000"]
    (output/"system21_load.dbg").write_text("\n".join(commands)+"\n")
    status = ["printf \"REQ=%04X ACK=%04X GO=%04X\",maincpu.w@90fff0,maincpu.w@90fff2,maincpu.w@20ffe0"]
    for tag,addr,expected in results:
        status.append(f'printf "{tag} result=%04X expected={expected:04X}",{tag}.dw@{addr:x}')
    (output/"system21_status.dbg").write_text("\n".join(status)+"\n")
    # A byte-for-byte expected word readback in Lua before touching registers.
    checks = []
    for cmd,p,base,tag,length,b in images:
        native = tag.startswith(PREFIX)
        checks.append({"tag":":"+tag,"space":"data" if cmd=="loadd" else "program",
                       "path":p.as_posix(),"base":base,"step":1 if native else 2,
                       "little":native and host_endian=="little"})
    def lua_string(s):
        return json.dumps(s,ensure_ascii=False)
    entries = []
    for c in checks:
        entries.append("{tag="+lua_string(c["tag"])+",space="+lua_string(c["space"])+
                       ",path="+lua_string(c["path"])+",base="+str(c["base"])+
                       ",step="+str(c["step"])+",little="+str(c["little"]).lower()+"}")
    lua = """-- Execute after system21_load.dbg, before resuming.
local devs = manager.machine.devices
local images = {
""" + ",\n".join(entries) + """
}
emu.pause()
local slave = assert(devs[":namcos21dsp_c67:dspslave0"])
assert((slave.state["STR1"].value & 0x1000)==0,"Slave B0 must be mapped as data")
for _,img in ipairs(images) do
    local d=assert(devs[img.tag])
    local s=assert(d.spaces[img.space])
    local f=assert(io.open(img.path,"rb"))
    local b=f:read("*a")
    f:close()
    assert(#b>0 and #b%2==0)
    for i=1,#b,2 do
        local a,z=b:byte(i,i+1)
        local word=img.little and z*256+a or a*256+z
        assert(s:read_u16(img.base+(i-1)//2*img.step)==word,
               "Debugger load verification failed: "..img.tag.." "..img.space)
    end
end
local host=assert(devs[":maincpu"])
local other=assert(devs[":slave"])
local master=assert(devs[":namcos21dsp_c67:dspmaster"])
for _,d in ipairs({host,other}) do
    d.state["SR"].value=0x2700
    d.state["PC"].value=0x100000
end
host.state["A7"].value=0x10fffc
other.state["A7"].value=0x13fffc
master.state["PC"].value=0x8000
slave.state["PC"].value=0x8000
assert(master.spaces["data"]:read_u16(0xfff0)==0,"GO mailbox not cleared")
print("Verified all six images and set four entry PCs. Resume in debugger with g.")
"""
    (output/"system21_entry.lua").write_text(lua,encoding="utf-8")
    return output

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root",type=Path,default=Path.cwd())
    ap.add_argument("-o","--output",type=Path,default=Path("build/debugger"))
    ap.add_argument("--host-endian",choices=("little","big"),default=sys.byteorder,
                    help="byte order of machine running MAME")
    args=ap.parse_args(argv)
    try:
        output=prepare(args.root,args.output,args.host_endian)
        print("Debugger scripts:",output)
        return 0
    except (CompileError,OSError,ValueError,KeyError,TypeError) as e:
        print("c25debug:",e,file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
