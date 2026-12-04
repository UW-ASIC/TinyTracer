#Cocotb tests for the RTU controller (the FSM inside src/rtu/rtu.sv)
#To run: make (in this folder)
#The top module is our test wrapper tb_rtu_controller.sv
#This file acts as the SRAM, and sets the outputs of the fake sub-blocks (done, hit, path_end, material...)
#Spec we check against: src/rtu/rtu.sv, docs/modules/rtu/rtu.md, docs/modules/rtu/shader_core.md
#and docs/encoding/scene.md

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

CLK_PERIOD_NS = 40  #25 MHz

#values of active (rtu_blk_t in tinytracer_pkg.sv)
BLK_CTRL, BLK_RAY_GEN, BLK_ISECT, BLK_SHADER = 0, 1, 2, 3

#material the shader core gives back when the path goes on (shader_core.md)
#the controller starts the ray generator with mode = material + 1
MAT_MATTE, MAT_MIRROR, MAT_GLASS = 0, 1, 2

MAX_BOUNCES = 8

#name of each fake sub-block inside the rtu
BLOCKS = {"rg": "u_ray_generator", "iu": "u_intersection_unit", "sh": "u_shader_core"}
ACTIVE = {"rg": BLK_RAY_GEN, "iu": BLK_ISECT, "sh": BLK_SHADER}

HDR_WORDS = 17

#Header words 0 to 16 (see docs/encoding/scene.md)
#Every word is different so we can tell if one ends up in the wrong register
HEADER = [
    0x2C4A, 0x2C4B, 0xF2B0,  #w0-w2: F.x, F.y, F.z
    0x2D41, 0xD2BF, 0x0000,  #w3-w5: R.x, R.y, R.z
    0x0969, 0x096A, 0x3E97,  #w6-w8: U.x, U.y, U.z
    0xEBF0, 0xFF6E, 0x8CFF,  #w9-w11: sky colours
    0x1122, 0x3344, 0x5566,  #w12-w14: ground colours
    (4 << 3) | 3,            #w15: BV_NUM = 4, SPP_LOG2 = 3
    0x0800,                  #w16: CAM_Z = 16.0
]

#Same header but 1 sample per pixel (SPP_LOG2 = 0), so a whole row of pixels is quick to run
HEADER_1SPP = HEADER[:15] + [(4 << 3) | 0] + HEADER[16:]

IMG_W = 512  #setup drives img_w = 512, and 512 is also the largest image, so a row is 512 pixels

SAMPLE = 0x123456789  #colour the fake shader core gives for a finished sample, {r, g, b} 12 bits each

VEC_MASK = (1 << 48) - 1


def vec3(x, y, z):
    #vec3_t is packed as {z, y, x}, so x is the lowest 16 bits
    return (z << 32) | (y << 16) | x


def other_value(name, value):
    #A different legal value for a sub-block output, used after done goes low
    #A controller that reads the output late will then see the wrong value and fail
    if name == "material":
        return (value + 1) % 3  #matte -> mirror -> glass -> matte
    if name in ("hit_point", "n"):
        return value ^ VEC_MASK
    return value ^ 1


async def sram_responder(dut, reads, header):
    #Fake SRAM (timing from docs/modules/sram/sram_control.md)
    #If we take an address in cycle k, the data comes back in cycle k + 2
    #We take the next address in the same cycle the data comes back, so 2 cycles per word
    #Every address we take gets added to reads
    pending = None #address we are waiting on
    wait = 0 #cycles left until its data comes back
    while True:
        resp = pending is not None and wait == 0
        ready = pending is None or resp
        dut.sram_resp_valid.value = int(resp)
        dut.sram_resp_rdata.value = header[pending] if resp and pending < HDR_WORDS else 0
        dut.sram_req_ready.value = int(ready)

        await ReadOnly()
        accepted = ready and int(dut.sram_req_valid.value) == 1
        addr = int(dut.sram_req_raddr.value)

        await RisingEdge(dut.clk)
        if resp:
            pending = None
        elif pending is not None:
            wait -= 1
        if accepted:
            reads.append(addr)
            pending, wait = addr, 1


async def setup(dut, header=HEADER):
    #Start the clock and the fake SRAM, hold reset for a bit, then let go
    #The SRAM sends back header for the header reads (HEADER unless a test picks another one)
    #Returns the list of addresses the SRAM gets asked for
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, "ns").start())

    rtu = dut.u_rtu
    rg = rtu.u_ray_generator
    iu = rtu.u_intersection_unit
    sh = rtu.u_shader_core

    dut.rst_n.value = 0
    dut.render.value = 0
    dut.img_w.value = 512
    dut.img_h.value = 512
    rg.done.value = 0
    rg.o_we.value = 0
    rg.d_we.value = 0
    rg.scratch_we.value = 0
    for name in ("done", "hit", "hit_ground", "hit_addr", "hit_flip", "hit_point", "n", "checker_bit"):
        getattr(iu, name).value = 0
    sh.done.value = 0
    sh.path_end.value = 0
    sh.material.value = 0
    sh.sample.value = SAMPLE
    dut.sram_req_ready.value = 0
    dut.sram_resp_valid.value = 0
    dut.sram_resp_rdata.value = 0

    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1

    #Start the SRAM after reset so it doesn't count a read left over from the last test
    reads = []
    cocotb.start_soon(sram_responder(dut, reads, header))
    await RisingEdge(dut.clk)
    return reads


async def send_render(dut):
    #Pulse render high for one cycle
    dut.render.value = 1
    await RisingEdge(dut.clk)
    dut.render.value = 0


def starts(dut):
    #start signals of the ray generator, intersection unit and shader core
    rtu = dut.u_rtu
    return int(rtu.rg_start.value), int(rtu.iu_start.value), int(rtu.sh_start.value)


def rg_mode(dut):
    #mode the ray generator sees (rtu.sv holds it after rg_start until the next rg_start)
    return int(dut.u_rtu.rg_mode_curr.value)


async def wait_for_start(dut, name, max_cycles):
    #Wait for rg_start, iu_start or sh_start to go high
    #Fails if it takes too long or if a different block starts first
    rtu = dut.u_rtu
    for _ in range(max_cycles):
        await ReadOnly()
        if int(getattr(rtu, f"{name}_start").value):
            return
        assert starts(dut) == (0, 0, 0), f"unexpected start {starts(dut)} while waiting for {name}_start"
        await RisingEdge(dut.clk)
    assert False, f"{name}_start not seen within {max_cycles} cycles"


async def check_one_cycle_pulse(dut, name):
    #Call this in the cycle start is high, it should be low again next cycle
    #No other block should start in that cycle either, since this one just started
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(getattr(dut.u_rtu, f"{name}_start").value) == 0, f"{name}_start held for more than one cycle"
    assert starts(dut) == (0, 0, 0), f"another block started right after {name}_start: {starts(dut)}"
    await RisingEdge(dut.clk)  #leave ReadOnly so the caller can write signals or await ReadOnly again


async def wait_for_header(dut, reads, max_cycles=2 * HDR_WORDS + 20):
    #Wait until all 17 header words have been read
    for _ in range(max_cycles):
        if len(reads) >= HDR_WORDS:
            return
        await RisingEdge(dut.clk)
    assert False, f"only {len(reads)} of {HDR_WORDS} header reads after {max_cycles} cycles: {reads}"


async def render_to_raygen_start(dut, reads):
    #Steps a few tests share: send render, load the header, see the first ray generator start
    await send_render(dut)
    await wait_for_start(dut, "rg", 2 * HDR_WORDS + 20)
    assert len(reads) == HDR_WORDS, f"rg_start before the header load finished: reads = {reads}"
    assert rg_mode(dut) == 0, f"expected rg mode 0 (camera ray), got {rg_mode(dut)}"
    await check_one_cycle_pulse(dut, "rg")


async def done_then_start(dut, done_block, next_block, mode=None, **outs):
    #Pulse done on one block for one cycle (with its outputs in outs), then check the next block
    #starts in the SAME cycle. rtu.sv does rg->iu, iu->sh and sh->rg (bounce) with no gap
    #Blocks are "rg", "iu" or "sh". mode is the ray generator mode we expect if next_block is "rg"
    #The outputs are only valid while done is high, so after that we change them
    #Returns new_sample and last_bounce in the start cycle (what the shader core sees with start)
    rtu = dut.u_rtu
    blk = getattr(rtu, BLOCKS[done_block])
    next_start = getattr(rtu, f"{next_block}_start")
    other_starts = [getattr(rtu, f"{name}_start") for name in BLOCKS if name != next_block]

    blk.done.value = 1
    for name, value in outs.items():
        getattr(blk, name).value = value

    await ReadOnly()
    assert int(next_start.value) == 1, f"{next_block}_start not in the same cycle as {done_block} done, starts = {starts(dut)}"
    assert all(int(s.value) == 0 for s in other_starts), f"another block started with {next_block}_start: {starts(dut)}"
    assert int(dut.sample_valid.value) == 0, f"sample_valid high on {done_block} done -> {next_block}_start"
    if mode is not None:
        assert rg_mode(dut) == mode, f"expected rg mode {mode}, got {rg_mode(dut)}"
    flags = (int(rtu.sh_new_sample.value), int(rtu.sh_last_bounce.value))

    await RisingEdge(dut.clk)
    blk.done.value = 0
    for name, value in outs.items():
        getattr(blk, name).value = other_value(name, value)
    await ReadOnly()
    assert int(next_start.value) == 0, f"{next_block}_start held for more than one cycle"
    assert starts(dut) == (0, 0, 0), f"another block started right after {next_block}_start: {starts(dut)}"
    active = int(rtu.active.value)
    assert active == ACTIVE[next_block], f"active = {active} after {next_block}_start, expected {ACTIVE[next_block]}"
    if mode is not None:
        assert rg_mode(dut) == mode, f"rg mode changed to {rg_mode(dut)} while the ray generator is busy, expected {mode}"
    await RisingEdge(dut.clk)
    return flags


async def end_sample(dut):
    #Shader core is done with path_end = 1 (sky, glow or black), so the sample is finished
    #rtu.sv goes to SAMPLE_WAIT for 1 cycle: sample_valid is high with the shader's colour,
    #and the accumulator takes it, so the camera ray for the next sample starts (mode 0) in that cycle
    #material is junk here, the controller should not use it when the path ends
    rtu = dut.u_rtu
    sh = rtu.u_shader_core
    sh.done.value = 1
    sh.path_end.value = 1
    sh.material.value = MAT_GLASS

    await ReadOnly()
    assert starts(dut) == (0, 0, 0), f"start {starts(dut)} in the same cycle as path_end, expected 1 cycle in SAMPLE_WAIT first"
    assert int(dut.sample_valid.value) == 0, "sample_valid in the same cycle as shader done"

    await RisingEdge(dut.clk)
    sh.done.value = 0
    sh.path_end.value = 0
    sh.material.value = MAT_MATTE
    await ReadOnly()
    assert int(dut.sample_valid.value) == 1, "sample_valid not high 1 cycle after path_end"
    colour = int(dut.sample_colour.value)
    assert colour == SAMPLE, f"sample colour {colour:#x}, expected {SAMPLE:#x}"
    assert starts(dut) == (1, 0, 0), f"expected only rg_start for the next sample, got {starts(dut)}"
    assert rg_mode(dut) == 0, f"expected rg mode 0 (camera ray) for the next sample, got {rg_mode(dut)}"

    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.sample_valid.value) == 0, "sample_valid high for more than one cycle"
    assert starts(dut) == (0, 0, 0), f"start {starts(dut)} right after the next sample's rg_start"
    assert int(rtu.active.value) == BLK_RAY_GEN, f"active = {int(rtu.active.value)}, expected BLK_RAY_GEN"
    await RisingEdge(dut.clk)


async def reach_iu_search(dut, header=HEADER):
    #Steps most path tests share: reset, render, header load, camera ray, then intersection unit start
    reads = await setup(dut, header)
    await render_to_raygen_start(dut, reads)
    await done_then_start(dut, "rg", "iu")


async def bounce(dut, material=MAT_MATTE, ground=0):
    #One full bounce, starting while the intersection unit is searching
    #surface hit -> shader core -> path goes on -> bounce ray (mode material + 1) -> search again
    #Returns new_sample and last_bounce the shader core saw with start
    flags = await done_then_start(dut, "iu", "sh", hit=1, hit_ground=ground)
    await done_then_start(dut, "sh", "rg", mode=material + 1, path_end=0, material=material)
    await done_then_start(dut, "rg", "iu")
    return flags


async def read_pixel(dut):
    #Read pix_x and pix_y, then move on to the next cycle
    await ReadOnly()
    pixel = (int(dut.u_rtu.pix_x.value), int(dut.u_rtu.pix_y.value))
    await RisingEdge(dut.clk)
    return pixel


async def sky_sample(dut):
    #Finish the current sample through the sky path, starting while the intersection unit is searching
    #no hit -> shader core -> path_end -> sample sent -> camera ray for the next sample -> search again
    #Returns the pixel of the next sample. We read it while the ray generator is busy
    await done_then_start(dut, "iu", "sh", hit=0, hit_ground=0)
    await end_sample(dut)
    pixel = await read_pixel(dut)
    await done_then_start(dut, "rg", "iu")
    return pixel


async def hold_without_done(dut, cycles, expected_active):
    #Keep every done low for some cycles while a block is working
    #The controller should not start anything and active should stay on the working block
    for i in range(cycles):
        await ReadOnly()
        assert starts(dut) == (0, 0, 0), f"start {starts(dut)} while waiting for done (cycle {i})"
        active = int(dut.u_rtu.active.value)
        assert active == expected_active, f"active = {active} while waiting for done, expected {expected_active}"
        await RisingEdge(dut.clk)


async def pulse_ignored_done(dut, block, cycles=5):
    #Pulse done on a block that is NOT active right now. The controller should ignore it,
    #so nothing should start in that cycle or the next few cycles
    done = getattr(dut.u_rtu, BLOCKS[block]).done
    done.value = 1
    for i in range(cycles):
        await ReadOnly()
        assert starts(dut) == (0, 0, 0), f"start {starts(dut)} after {block} done while {block} was not active (cycle {i})"
        assert int(dut.sample_valid.value) == 0, f"sample_valid after {block} done while {block} was not active"
        await RisingEdge(dut.clk)
        done.value = 0


@cocotb.test()
async def test_reset_idle(dut):
    #After reset with no render, the controller should just sit there
    #No starts and no SRAM reads
    reads = await setup(dut)

    for i in range(20):
        await ReadOnly()
        assert starts(dut) == (0, 0, 0), f"start pulse {starts(dut)} while idle (cycle {i})"
        assert int(dut.sram_req_valid.value) == 0, f"SRAM read request while idle (cycle {i})"
        await RisingEdge(dut.clk)
    assert reads == [], f"SRAM reads while idle: {reads}"


@cocotb.test()
async def test_start_render(dut):
    #Render while idle should start loading the header
    #The first read should be address 0, with active = BLK_CTRL
    reads = await setup(dut)
    await ClockCycles(dut.clk, 5)
    await send_render(dut)

    for _ in range(5):
        await ReadOnly()
        if int(dut.sram_req_valid.value):
            break
        await RisingEdge(dut.clk)
    else:
        assert False, "no SRAM read within 5 cycles of render"

    assert int(dut.sram_req_raddr.value) == 0, f"first header read at {int(dut.sram_req_raddr.value)}, expected 0"
    assert int(dut.u_rtu.active.value) == BLK_CTRL, f"active = {int(dut.u_rtu.active.value)} during header load, expected BLK_CTRL"
    assert starts(dut) == (0, 0, 0), "sub-block started during header load"


@cocotb.test()
async def test_header_load(dut):
    #Should read exactly 17 words, addresses 0 to 16 in order
    #Then check a few of the header registers got the right values
    reads = await setup(dut)
    await send_render(dut)
    await wait_for_header(dut, reads)
    await ClockCycles(dut.clk, 20)  #make sure there is no 18th read

    assert reads == list(range(HDR_WORDS)), f"header reads {reads}, expected 0..16 in order"

    rtu = dut.u_rtu
    assert int(rtu.hdr_f.value) == vec3(*HEADER[0:3]), f"hdr_f = {int(rtu.hdr_f.value):#x}"
    assert int(rtu.cam_z.value) == HEADER[16], f"cam_z = {int(rtu.cam_z.value):#x}"
    assert int(dut.spp_log2.value) == HEADER[15] & 0x7, f"spp_log2 = {int(dut.spp_log2.value)}"


@cocotb.test()
async def test_header_done_starts_raygen(dut):
    #After the header is loaded, the controller should start the ray generator
    #in mode 0 (camera ray) for one cycle, and set active to the ray generator
    reads = await setup(dut)
    await render_to_raygen_start(dut, reads)
    #active changes at the end of the start cycle, so it should be BLK_RAY_GEN now
    assert int(dut.u_rtu.active.value) == BLK_RAY_GEN, f"active = {int(dut.u_rtu.active.value)}, expected BLK_RAY_GEN"


@cocotb.test()
async def test_raygen_done_starts_isect(dut):
    #When the ray generator is done, the controller should start the intersection unit
    #in the same cycle, and active should move to the intersection unit
    reads = await setup(dut)
    await render_to_raygen_start(dut, reads)

    #Pretend the ray generator is busy for a few cycles, nothing else should start
    for _ in range(5):
        await ReadOnly()
        assert starts(dut) == (0, 0, 0), f"start {starts(dut)} before rg_done"
        await RisingEdge(dut.clk)

    await done_then_start(dut, "rg", "iu")


@cocotb.test()
async def test_sky_path(dut):
    #Ray hit nothing. The controller should start the shader core in the same cycle,
    #keep the ray registers as they were, and when the shader core ends the path,
    #send the sample (1 cycle in SAMPLE_WAIT) and start the next camera ray
    await reach_iu_search(dut)
    rtu = dut.u_rtu
    before = (int(rtu.ray_o.value), int(rtu.ray_n.value), int(rtu.flip.value))
    #hit point, normal and flip are junk when there is no hit, so they should not be saved
    await done_then_start(dut, "iu", "sh", hit=0, hit_ground=0, hit_point=vec3(1, 2, 3), n=vec3(4, 5, 6), hit_flip=1)
    after = (int(rtu.ray_o.value), int(rtu.ray_n.value), int(rtu.flip.value))
    assert after == before, f"ray registers changed on a sky hit: {before} -> {after}"
    await end_sample(dut)


@cocotb.test()
async def test_object_path(dut):
    #Ray hit an object. The controller should start the shader core in the same cycle
    #and save the hit point, normal and flip from the intersection unit into ray_o, ray_n and flip
    #(the next bounce ray starts from there). We change those outputs after done, so they
    #have to be saved in the done cycle
    #Old version: object hit -> intersection unit mode 1 (read object). Reading the object
    #is now inside the intersection unit and shader core, so the controller only does this part
    await reach_iu_search(dut)
    rtu = dut.u_rtu
    point, normal = vec3(0x0100, 0x0200, 0x0300), vec3(0x0000, 0x4000, 0x0000)
    await done_then_start(dut, "iu", "sh", hit=1, hit_ground=0, hit_point=point, n=normal, hit_flip=1)
    assert int(rtu.ray_o.value) == point, f"ray_o = {int(rtu.ray_o.value):#x}, expected hit point {point:#x}"
    assert int(rtu.ray_n.value) == normal, f"ray_n = {int(rtu.ray_n.value):#x}, expected normal {normal:#x}"
    assert int(rtu.flip.value) == 1, "flip not saved from the intersection unit"


@cocotb.test()
async def test_emissive_object(dut):
    #Object glows. The shader core decides that and ends the path with path_end = 1,
    #so the controller should send the sample and start a new camera ray (mode 0), not bounce,
    #even though the ray hit something. The next shade should be the first of a new sample
    await reach_iu_search(dut)
    await done_then_start(dut, "iu", "sh", hit=1, hit_ground=0)
    await end_sample(dut)
    await done_then_start(dut, "rg", "iu")
    new_sample, last_bounce = await done_then_start(dut, "iu", "sh", hit=0, hit_ground=0)
    assert new_sample == 1, "new_sample not set after a glowing object ended the sample"
    assert last_bounce == 0, "last_bounce set at the start of a new sample"


@cocotb.test()
async def test_diffuse_bounce(dut):
    #Matte object under the bounce limit. The shader core gives path_end = 0 and material = matte,
    #so the controller should start the ray generator in the same cycle with mode = material + 1 = 1
    #The material changes after done, so the mode has to be saved (we check it stays 1 while
    #the ray generator works). Then the bounce ray is searched like normal
    await reach_iu_search(dut)
    await done_then_start(dut, "iu", "sh", hit=1, hit_ground=0)
    await done_then_start(dut, "sh", "rg", mode=MAT_MATTE + 1, path_end=0, material=MAT_MATTE)
    for i in range(10):
        await ReadOnly()
        assert rg_mode(dut) == 1, f"rg mode changed to {rg_mode(dut)} while the ray generator is busy (cycle {i})"
        assert starts(dut) == (0, 0, 0)
        await RisingEdge(dut.clk)
    await done_then_start(dut, "rg", "iu")


@cocotb.test()
async def test_bounce_material_modes(dut):
    #Bounce ray mode should be material + 1 for every material the shader core can give
    #matte -> 1, mirror -> 2, glass -> 3
    #Old version: diffuse object -> intersection unit mode 2 (hit point and normal). That is now
    #part of the intersection unit's one search, so this test checks the other bounce materials instead
    await reach_iu_search(dut)
    for material in (MAT_MATTE, MAT_MIRROR, MAT_GLASS):
        await bounce(dut, material)


@cocotb.test()
async def test_ground_bounce(dut):
    #Ray hit the ground. The controller handles it like any other hit: start the shader core,
    #save the hit point. The shader core says the ground is matte (shader_core.md),
    #so the bounce ray should be mode 1
    await reach_iu_search(dut)
    rtu = dut.u_rtu
    point = vec3(0x0A00, 0x0B00, 0x0000)
    await done_then_start(dut, "iu", "sh", hit=1, hit_ground=1, hit_point=point, n=vec3(0, 0, 0x4000))
    assert int(rtu.ray_o.value) == point, f"ray_o = {int(rtu.ray_o.value):#x}, expected ground hit point {point:#x}"
    await done_then_start(dut, "sh", "rg", mode=MAT_MATTE + 1, path_end=0, material=MAT_MATTE)
    await done_then_start(dut, "rg", "iu")


@cocotb.test()
async def test_bounce_limit(dut):
    #last_bounce tells the shader core the next surface hit should give black instead of bouncing
    #It should be 0 for the first 8 shades of a sample and 1 for the 9th (after 8 bounces)
    #Then the shader core ends the path, and the next sample should start with last_bounce = 0 again
    await reach_iu_search(dut)
    flags = []
    for _ in range(MAX_BOUNCES):
        _, last_bounce = await bounce(dut)
        flags.append(last_bounce)
    _, last_bounce = await done_then_start(dut, "iu", "sh", hit=1, hit_ground=0)
    flags.append(last_bounce)
    assert flags == [0] * MAX_BOUNCES + [1], f"last_bounce at each shade was {flags}, expected 8 zeros then 1"

    await end_sample(dut)
    await done_then_start(dut, "rg", "iu")
    _, last_bounce = await done_then_start(dut, "iu", "sh", hit=1, hit_ground=0)
    assert last_bounce == 0, "last_bounce still set on the first shade of the next sample"


@cocotb.test()
async def test_new_sample_flag(dut):
    #new_sample tells the shader core to reset the attenuation. It should be 1 with the first
    #shader start of each sample and 0 for the shades after a bounce
    #Old version: glow wins at the bounce limit. The shader core decides that now, not the controller
    await reach_iu_search(dut)
    first, _ = await bounce(dut)
    second, _ = await bounce(dut)
    third, _ = await done_then_start(dut, "iu", "sh", hit=0, hit_ground=0)
    assert (first, second, third) == (1, 0, 0), f"new_sample on shades 1-3 was {(first, second, third)}, expected (1, 0, 0)"

    await end_sample(dut)
    await done_then_start(dut, "rg", "iu")
    nxt, _ = await done_then_start(dut, "iu", "sh", hit=0, hit_ground=0)
    assert nxt == 1, "new_sample not set on the first shade of the next sample"


@cocotb.test()
async def test_next_sample_same_pixel(dut):
    #HEADER asks for 8 samples per pixel, so after the first sample the controller
    #should start another camera ray for the same pixel. The first pixel is (0, 0)
    await reach_iu_search(dut)
    first = await read_pixel(dut)
    assert first == (0, 0), f"first pixel is {first}, expected (0, 0)"
    pixel = await sky_sample(dut)
    assert pixel == first, f"pixel changed to {pixel} after 1 of 8 samples"


@cocotb.test()
async def test_last_sample_next_pixel(dut):
    #Each pixel should last exactly 8 samples, then the next pixel starts
    #We go through 2 full pixels, so a sample counter that doesn't reset fails on the second one
    samples = 1 << (HEADER[15] & 0x7)
    await reach_iu_search(dut)
    pixels = [await read_pixel(dut)]
    for _ in range(2 * samples):
        pixels.append(await sky_sample(dut))
    expected = [(n // samples, 0) for n in range(2 * samples + 1)]
    assert pixels == expected, f"pixel of each sample was {pixels}, expected {expected}"


@cocotb.test()
async def test_end_of_row(dut):
    #1 sample per pixel. x should count 0 to 511 with y = 0, then the next pixel is (0, 1)
    await reach_iu_search(dut, HEADER_1SPP)
    pixel = await read_pixel(dut)
    for n in range(IMG_W + 1):
        expected = (n % IMG_W, n // IMG_W)
        assert pixel == expected, f"sample {n} was at pixel {pixel}, expected {expected}"
        if n < IMG_W:
            pixel = await sky_sample(dut)


@cocotb.test()
async def test_wait_for_done(dut):
    #While a block is working, the controller should just wait for its done
    #We hold the ray generator, then the intersection unit, then the shader core for 30 cycles each
    #and check nothing starts early. After each done the next block should start like normal
    reads = await setup(dut)
    await render_to_raygen_start(dut, reads)
    await hold_without_done(dut, 30, BLK_RAY_GEN)
    await done_then_start(dut, "rg", "iu")
    await hold_without_done(dut, 30, BLK_ISECT)
    await done_then_start(dut, "iu", "sh", hit=0, hit_ground=0)
    await hold_without_done(dut, 30, BLK_SHADER)
    await end_sample(dut)


@cocotb.test()
async def test_ignores_done_from_idle_block(dut):
    #Only the active block's done should move the controller forward
    #A done from a block that isn't running should do nothing
    reads = await setup(dut)
    await render_to_raygen_start(dut, reads)
    rtu = dut.u_rtu

    #ray generator is active, so done from the other two should be ignored
    #(with outputs that would cause a hit or a bounce if the controller used them)
    rtu.u_intersection_unit.hit.value = 1
    rtu.u_shader_core.path_end.value = 0
    await pulse_ignored_done(dut, "iu")
    await pulse_ignored_done(dut, "sh")
    await done_then_start(dut, "rg", "iu")

    #intersection unit is active now
    await pulse_ignored_done(dut, "rg")
    await pulse_ignored_done(dut, "sh")
    await done_then_start(dut, "iu", "sh", hit=0, hit_ground=0)

    #shader core is active now
    await pulse_ignored_done(dut, "rg")
    await pulse_ignored_done(dut, "iu")
    await end_sample(dut)


@cocotb.test()
async def test_reset_mid_render(dut):
    #Reset in the middle of a render should drop everything
    #After reset the controller should sit idle, and a new render should start over:
    #load the header again from address 0 and begin at pixel (0, 0)
    #We use 1 sample per pixel and get to pixel (3, 0) first, so the pixel counter isn't already 0
    reads = await setup(dut, HEADER_1SPP)
    await render_to_raygen_start(dut, reads)
    await done_then_start(dut, "rg", "iu")
    for _ in range(3):
        pixel = await sky_sample(dut)
    assert pixel == (3, 0), f"before reset we are at pixel {pixel}, expected (3, 0)"

    #reset in the middle of the intersection unit search
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    reads.clear()

    for i in range(20):
        await ReadOnly()
        assert starts(dut) == (0, 0, 0), f"start {starts(dut)} after reset with no render (cycle {i})"
        assert int(dut.sram_req_valid.value) == 0, f"SRAM read after reset with no render (cycle {i})"
        assert int(dut.u_rtu.active.value) == BLK_CTRL, f"active = {int(dut.u_rtu.active.value)} after reset"
        await RisingEdge(dut.clk)
    assert reads == [], f"SRAM reads after reset with no render: {reads}"

    await render_to_raygen_start(dut, reads)
    assert reads == list(range(HDR_WORDS)), f"header reads after reset {reads}, expected 0..16 in order"
    pixel = await read_pixel(dut)
    assert pixel == (0, 0), f"first pixel after reset is {pixel}, expected (0, 0)"
