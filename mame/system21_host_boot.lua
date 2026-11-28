-- Run in a disposable C67 MAME session after the original boot.
-- Set S21_ROOT in the Lua console before dofile(). This does not reset CPUs.
local root = assert(S21_ROOT, "Set S21_ROOT to the compiler repository path")
local devices = manager.machine.devices
local prefix = ":namcos21dsp_c67:"
local jobs = {}

local function bytes(path)
    local f = assert(io.open(root .. "/" .. path, "rb"))
    local b = assert(f:read("*a"))
    f:close()
    assert(#b > 0 and #b % 2 == 0, "Invalid binary " .. path)
    return b
end

local function cpu(tag)
    return assert(devices[tag], "Missing CPU " .. tag)
end

local function image(dev, space_name, path, base, last, step)
    local space = assert(dev.spaces[space_name])
    assert(space.shift == (step == 1 and -1 or 0), "Unexpected address granularity")
    local b = bytes(path)
    assert(base + #b // 2 * step - 1 <= last, "Image exceeds RAM: " .. path)
    return {space=space, bytes=b, base=base, step=step}
end

local function load(img)
    for i=1,#img.bytes,2 do
        local hi,lo = img.bytes:byte(i,i+1)
        img.space:write_u16(img.base + (i-1)//2 * img.step, hi*256+lo)
    end
    for i=1,#img.bytes,2 do
        local hi,lo = img.bytes:byte(i,i+1)
        local a = img.base + (i-1)//2 * img.step
        assert(img.space:read_u16(a)==hi*256+lo, string.format("RAM verification failed at %X",a))
    end
end

local function reg(dev, name)
    return assert(dev.state[name], "Missing state " .. name)
end

emu.pause()
local host = cpu(":maincpu")
local other = cpu(":slave")
local master = cpu(prefix.."dspmaster")
local slave = cpu(prefix.."dspslave0")
assert((reg(slave,"STR1").value & 0x1000)==0, "Slave B0 must be mapped as data")

-- Preflight all six binaries before modifying RAM.
jobs = {
    image(host,"program","m68k/master.bin",0x100000,0x10efff,2),
    image(other,"program","m68k/slave.bin",0x100000,0x13dfff,2),
    image(master,"program","build/master/program.bin",0x8000,0xbfff,1),
    image(master,"data","build/master/data.bin",0x9000,0xefff,1),
    image(slave,"program","build/slave/program.bin",0x8000,0x8fff,1),
    image(slave,"data","build/slave/data.bin",0x0200,0x03ff,1)
}
for _,dev in ipairs({host,other,master,slave}) do reg(dev,"PC") end
for _,dev in ipairs({host,other}) do reg(dev,"SR"); reg(dev,"A7") end
for _,img in ipairs(jobs) do load(img) end

-- Clean custom host mailbox; verify the actual cross-CPU mapping.
local hp = host.spaces["program"]
local op = other.spaces["program"]
hp:write_u16(0x90fff0,0)
hp:write_u16(0x90fff2,0)
hp:write_u16(0x20ffe0,0x1234)
assert(master.spaces["data"]:read_u16(0xfff0)==0x1234,"DSP shared mapping mismatch")
assert(op:read_u16(0x20ffe0)==0x1234,"Slave host DSP mapping mismatch")
hp:write_u16(0x20ffe0,0)
assert(op:read_u16(0x90fff0)==0 and op:read_u16(0x90fff2)==0,"Host shared mapping mismatch")

-- Avoid reset after setting PCs. CRT0 sets stack and zeroes BSS.
reg(host,"SR").value=0x2700
reg(other,"SR").value=0x2700
reg(host,"A7").value=0x10fffc
reg(other,"A7").value=0x13fffc
reg(host,"PC").value=0x100000
reg(other,"PC").value=0x100000
reg(master,"PC").value=0x8000
reg(slave,"PC").value=0x8000

function s21_boot_status()
    print(string.format("REQ=%04X ACK=%04X GO=%04X",
        hp:read_u16(0x90fff0),hp:read_u16(0x90fff2),
        master.spaces["data"]:read_u16(0xfff0)))
    for _,dev in ipairs({host,other,master,slave}) do
        print(dev.tag,string.format("PC=%X",reg(dev,"PC").value))
    end
end
print("Host and DSP images loaded. Call emu.unpause(); inspect with s21_boot_status().")
