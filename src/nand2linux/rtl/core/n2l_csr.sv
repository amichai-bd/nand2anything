// Machine and supervisor CSR, privilege, trap, and xRET owner.
//----------------------------------------------------------
// 1. Hold the current privilege level (M/S/U, reset M) and read or update
//    the package-owned machine- and supervisor-mode CSR set with the
//    WARL/WLRL rules of the RISC-V Privileged Architecture (Volume II,
//    "Machine-Level ISA" and "Supervisor-Level ISA").
// 2. Decide CSR legality: unimplemented address, write to a read-only
//    address, insufficient privilege (address bits [9:8]), counter aliases
//    gated by mcounteren/scounteren, satp from S under mstatus.TVM; and the
//    privilege legality of mret/sret/wfi/sfence.vma (TSR, TW, TVM, U-mode).
// 3. Capture trap context in Q102H for synchronous exceptions and for the
//    interrupt rv_ctrl accepts: into mepc/mcause/mtval with the mstatus
//    MIE/MPIE/MPP push and privilege M, or, when medeleg/mideleg delegates
//    the cause and the trap comes from S or U, into sepc/scause/stval with
//    the SIE/SPIE/SPP push and privilege S ("Machine Trap Delegation
//    (medeleg and mideleg) Registers"); pop the machine stack on mret and
//    the supervisor stack on sret.
// 4. Return the direct/vectored mtvec or stvec target and the mepc/sepc
//    redirect targets to rv_ctrl.
// 5. Count cycles and successfully retired non-trap instructions; land
//    counter-file writes (mcycle/h, minstret/h, mcountinhibit) when the
//    writer retires so the writer is not counted (spec 3.1.10).
// 6. Reflect the interrupt lines (sampled into a register each cycle) and
//    the software-writable supervisor pending bits in mip and publish the
//    highest-priority interrupt that is pending, enabled, and deliverable:
//    a non-delegated one for M before a delegated one for S, MEI > MSI >
//    MTI > SEI > SSI > STI within a level
//    ("Machine Interrupt (mip and mie) Registers", "Supervisor Interrupt
//    (sip and sie) Registers"), plus the wfi wake-up.
// 7. Hold satp (Sv32 MODE and PPN) and publish the translation context
//    of the Q102H data access to rv_mmu: the effective privilege (MPP under
//    MPRV, "Memory Privilege in mstatus Register"), SUM, MXR, and whether
//    translation applies (Sv32 below M).
//----------------------------------------------------------
// rv_ctrl remains the sole owner of valid, stall, flush, redirect
// qualification, and retire-valid policy. This module owns only values.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_csr
(
    input  logic          clk,
    input  logic          rst,
    input  n2l_pkg::t_pmon_events pmon_events,
    input  n2l_pkg::t_csr_req      csr_req_Q102H,
    input  logic          csr_req_valid_Q102H,
    input  n2l_pkg::t_csr_trap_req csr_trap_req_Q102H,
    input  n2l_pkg::t_retire       retire_Q105H,
    input  logic          retire_valid_Q105H,
    input  n2l_pkg::t_irq_lines    irq_lines,
    // Platform real-time counter (the CLINT mtime on n2l_soc): the value
    // the read-only time/timeh CSRs return ("Zicntr" counters: "The time CSR
    // ... counts wall-clock real time" and is "a read-only shadow of the
    // memory-mapped mtime register")
    input  logic [63:0]   mtime,
    // rv_ctrl accepts the published interrupt on the current Q102H slot
    input  logic          irq_take_Q102H,

    output n2l_pkg::t_csr_resp     csr_resp_Q102H,
    output n2l_pkg::t_csr_irq      csr_irq_Q102H,
    output n2l_pkg::t_csr_mmu      csr_mmu_Q102H
);

    n2l_pkg::t_csr_state csr_state;
    n2l_pkg::t_csr_state next_csr_state;

    logic [3:0][63:0] hpm_count, next_hpm_count;
    n2l_pkg::t_pmon_cfg [3:0] pmon_cfg, next_pmon_cfg;

    // Direct edge sampling; writes are already serialized and legalized.
    always_comb begin
        next_hpm_count = hpm_count;
        next_pmon_cfg = pmon_cfg;
        for (int i = 0; i < 4; i++) begin
            if (!csr_state.mcountinhibit[i+3] &&
                n2l_pkg::pmon_selected(pmon_events, pmon_cfg[i].event_sel))
                next_hpm_count[i] = hpm_count[i] + 64'd1;
            if (counter_write_Q104H) begin
                if (retire_Q105H.csr_addr == (12'hb03 + 12'(i)))
                    next_hpm_count[i] = {hpm_count[i][63:32], retire_Q105H.csr_wdata};
                if (retire_Q105H.csr_addr == (12'hb83 + 12'(i)))
                    next_hpm_count[i] = {retire_Q105H.csr_wdata, hpm_count[i][31:0]};
                if (retire_Q105H.csr_addr == (12'h323 + 12'(i)))
                    next_pmon_cfg[i].event_sel = n2l_pkg::pmon_legal_event(retire_Q105H.csr_wdata);
            end
        end
    end
    `N2A_DFF_RST(hpm_count, next_hpm_count, clk, rst)
    `N2A_DFF_RST(pmon_cfg, next_pmon_cfg, clk, rst)

    logic [63:0] mcycle;
    logic [63:0] next_mcycle;
    logic [63:0] minstret;
    logic [63:0] next_minstret;
    logic priv_machine_Q102H;
    logic priv_supervisor_Q102H;
    logic priv_user_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] mip_Q102H;
    // Registered sample of the platform interrupt lines (the mip line bits)
    n2l_pkg::t_irq_lines irq_lines_q;
    logic [n2l_pkg::RV_XLEN-1:0] mstatus_read_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] sstatus_read_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] sie_read_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] sip_read_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] mstatus_write_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] mie_write_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] mip_write_Q102H;
    logic irq_machine_enable_Q102H;
    logic irq_supervisor_enable_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] irq_machine_pending_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] irq_supervisor_pending_Q102H;
    logic irq_to_supervisor_Q102H;
    logic synchronous_delegated_Q102H;
    logic trap_delegated_Q102H;
    logic counter_write_Q104H;
    logic mcycle_write_Q104H;
    logic minstret_write_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0] csr_rd_data_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] csr_write_value_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] csr_rmw_base_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] csr_write_legal_Q102H;
    logic csr_addr_implemented_Q102H;
    logic csr_addr_read_only_Q102H;
    logic csr_priv_insufficient_Q102H;
    logic csr_counter_alias_denied_Q102H;
    logic csr_access_illegal_Q102H;
    logic csr_write_accepted_Q102H;
    logic csr_satp_tvm_denied_Q102H;
    logic mret_illegal_Q102H;
    logic sret_illegal_Q102H;
    logic wfi_illegal_Q102H;
    logic sfence_vma_illegal_Q102H;
    n2l_pkg::t_priv mmu_eff_priv_Q102H;
    logic priv_insn_illegal_Q102H;
    logic illegal_trap_Q102H;
    logic lfsr_feedback;
    logic synchronous_trap_Q102H;
    logic trap_Q102H;
    logic mret_Q102H;
    logic sret_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] synchronous_cause_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] trap_cause_Q102H;
    logic [n2l_pkg::RV_XLEN-1:0] trap_value_Q102H;

    assign mcycle = {csr_state.mcycleh, csr_state.mcycle};
    assign minstret = {csr_state.minstreth, csr_state.minstret};

    // Current privilege level (before this slot's effect)
    assign priv_machine_Q102H    = csr_state.priv == n2l_pkg::PRIV_MACHINE;
    assign priv_supervisor_Q102H = csr_state.priv == n2l_pkg::PRIV_SUPERVISOR;
    assign priv_user_Q102H       = csr_state.priv == n2l_pkg::PRIV_USER;

    // The interrupt lines are sampled into a register every cycle, so mip and
    // the interrupt decision below start from flops: nothing of the in-flight
    // access (its address, translation, fault, or the CLINT/PLIC write it
    // merges into the lines this cycle) reaches irq_take_Q102H in rv_ctrl.
    // The sample lags the live lines by one edge; rv_ctrl replays the Q102H
    // slot for that edge after a CLINT/PLIC access (in Q103H) or a UART,
    // PS/2 or mailbox access (in Q104H), so every instruction observes the
    // interrupt state it observed with the live lines (platform MAS
    // "Interrupt acceptance")
    `N2A_DFF_RST(irq_lines_q, irq_lines, clk, rst)

    // mip: the machine bits mirror the level-sensitive lines (MSIP and MTIP
    // live in the CLINT, MEIP in the PLIC); the supervisor bits SSIP/STIP/SEIP
    // are the software-writable state M-mode uses to deliver interrupts to S,
    // and SEIP reads as the OR of that bit and the PLIC's S-context line
    // ("Machine Interrupt (mip and mie) Registers": "the value of the SEIP bit
    // returned in the rd destination register is the logical-OR of the
    // software-writable bit and the interrupt signal from the interrupt
    // controller")
    always_comb begin
        mip_Q102H = csr_state.mip;
        mip_Q102H[n2l_pkg::CSR_MIP_MSIP_BIT] = irq_lines_q.sw_irq;
        mip_Q102H[n2l_pkg::CSR_MIP_MTIP_BIT] = irq_lines_q.timer_irq;
        mip_Q102H[n2l_pkg::CSR_MIP_SEIP_BIT] = csr_state.mip[n2l_pkg::CSR_MIP_SEIP_BIT] |
                                              irq_lines_q.s_ext_irq;
        mip_Q102H[n2l_pkg::CSR_MIP_MEIP_BIT] = irq_lines_q.ext_irq;
    end

    // Read-modify-write base of a CSRRS/CSRRC: the read value, except that
    // for mip and its sip view only the software-writable SEIP bit takes part
    // (same section: "Only the software-writable SEIP bit participates in the
    // read-modify-write sequence of a CSRRS or CSRRC instruction")
    always_comb begin
        csr_rmw_base_Q102H = csr_rd_data_Q102H;
        if ((csr_req_Q102H.addr == n2l_pkg::CSR_MIP) || (csr_req_Q102H.addr == n2l_pkg::CSR_SIP))
            csr_rmw_base_Q102H[n2l_pkg::CSR_MIP_SEIP_BIT] =
                csr_state.mip[n2l_pkg::CSR_MIP_SEIP_BIT] &&
                ((csr_req_Q102H.addr == n2l_pkg::CSR_MIP) ||
                 csr_state.mideleg[n2l_pkg::CSR_MIP_SEIP_BIT]);
    end

    // Supervisor views: sstatus is the masked mstatus, sie/sip the mie/mip
    // bits delegated by mideleg ("Supervisor Interrupt (sip and sie)
    // Registers": non-delegated bits read zero)
    assign mstatus_read_Q102H = n2l_pkg::csr_mstatus_read(csr_state.mstatus);
    assign sstatus_read_Q102H = mstatus_read_Q102H & n2l_pkg::CSR_SSTATUS_RD_MASK;
    assign sie_read_Q102H = csr_state.mie & csr_state.mideleg;
    assign sip_read_Q102H = mip_Q102H & csr_state.mideleg;

    // Counter-file writes land at the writer's retirement ("after the writing
    // instruction has otherwise completed"): the writer is not counted, both
    // halves of a 64-bit write land atomically, and rv_ctrl replays a
    // counter-file access until every older instruction has retired.
    assign counter_write_Q104H = retire_valid_Q105H && retire_Q105H.csr_write &&
                                 n2l_pkg::csr_addr_counter_file(retire_Q105H.csr_addr);
    assign mcycle_write_Q104H = counter_write_Q104H &&
                                ((retire_Q105H.csr_addr == n2l_pkg::CSR_MCYCLE) ||
                                 (retire_Q105H.csr_addr == n2l_pkg::CSR_MCYCLEH));
    assign minstret_write_Q104H = counter_write_Q104H &&
                                  ((retire_Q105H.csr_addr == n2l_pkg::CSR_MINSTRET) ||
                                   (retire_Q105H.csr_addr == n2l_pkg::CSR_MINSTRETH));

    //----------------------------------------------------------
    // Read and legality decode
    //----------------------------------------------------------

    // Read mux over the implemented address set
    always_comb begin
        csr_rd_data_Q102H = '0;
        csr_addr_implemented_Q102H = 1'b1;

        unique case (csr_req_Q102H.addr)
            n2l_pkg::CSR_MVENDORID:  csr_rd_data_Q102H = n2l_pkg::CSR_MVENDORID_VALUE;
            n2l_pkg::CSR_MARCHID:    csr_rd_data_Q102H = n2l_pkg::CSR_MARCHID_VALUE;
            n2l_pkg::CSR_MIMPID:     csr_rd_data_Q102H = n2l_pkg::CSR_MIMPID_VALUE;
            n2l_pkg::CSR_MHARTID:    csr_rd_data_Q102H = n2l_pkg::CSR_MHARTID_VALUE;
            n2l_pkg::CSR_MCONFIGPTR: csr_rd_data_Q102H = n2l_pkg::CSR_MCONFIGPTR_VALUE;
            n2l_pkg::CSR_MSTATUS:    csr_rd_data_Q102H = mstatus_read_Q102H;
            n2l_pkg::CSR_MSTATUSH:   csr_rd_data_Q102H = n2l_pkg::CSR_MSTATUSH_VALUE;
            n2l_pkg::CSR_MISA:       csr_rd_data_Q102H = n2l_pkg::CSR_MISA_VALUE;
            n2l_pkg::CSR_MEDELEG:    csr_rd_data_Q102H = csr_state.medeleg;
            n2l_pkg::CSR_MIDELEG:    csr_rd_data_Q102H = csr_state.mideleg;
            n2l_pkg::CSR_MIE:        csr_rd_data_Q102H = csr_state.mie;
            n2l_pkg::CSR_MIP:        csr_rd_data_Q102H = mip_Q102H;
            n2l_pkg::CSR_MTVEC:      csr_rd_data_Q102H = csr_state.mtvec;
            n2l_pkg::CSR_MCOUNTEREN: csr_rd_data_Q102H = csr_state.mcounteren;
            n2l_pkg::CSR_MENVCFG,
            n2l_pkg::CSR_MENVCFGH:   csr_rd_data_Q102H = n2l_pkg::CSR_MENVCFG_VALUE;
            n2l_pkg::CSR_MCOUNTINHIBIT: csr_rd_data_Q102H = csr_state.mcountinhibit;
            n2l_pkg::CSR_MSCRATCH:   csr_rd_data_Q102H = csr_state.mscratch;
            n2l_pkg::CSR_MEPC:       csr_rd_data_Q102H = csr_state.mepc;
            n2l_pkg::CSR_MCAUSE:     csr_rd_data_Q102H = csr_state.mcause;
            n2l_pkg::CSR_MTVAL:      csr_rd_data_Q102H = csr_state.mtval;
            n2l_pkg::CSR_MCYCLE:     csr_rd_data_Q102H = csr_state.mcycle;
            n2l_pkg::CSR_MCYCLEH:    csr_rd_data_Q102H = csr_state.mcycleh;
            n2l_pkg::CSR_MINSTRET:   csr_rd_data_Q102H = csr_state.minstret;
            n2l_pkg::CSR_MINSTRETH:  csr_rd_data_Q102H = csr_state.minstreth;
            n2l_pkg::CSR_N2L_LFSR:  csr_rd_data_Q102H = csr_state.n2l_lfsr;

            // Supervisor CSRs ("Supervisor CSRs"): views of mstatus/mie/mip,
            // the supervisor trap registers, satp, and read-only-zero senvcfg
            n2l_pkg::CSR_SSTATUS:    csr_rd_data_Q102H = sstatus_read_Q102H;
            n2l_pkg::CSR_SIE:        csr_rd_data_Q102H = sie_read_Q102H;
            n2l_pkg::CSR_SIP:        csr_rd_data_Q102H = sip_read_Q102H;
            n2l_pkg::CSR_STVEC:      csr_rd_data_Q102H = csr_state.stvec;
            n2l_pkg::CSR_SCOUNTEREN: csr_rd_data_Q102H = csr_state.scounteren;
            n2l_pkg::CSR_SENVCFG:    csr_rd_data_Q102H = n2l_pkg::CSR_SENVCFG_VALUE;
            n2l_pkg::CSR_SSCRATCH:   csr_rd_data_Q102H = csr_state.sscratch;
            n2l_pkg::CSR_SEPC:       csr_rd_data_Q102H = csr_state.sepc;
            n2l_pkg::CSR_SCAUSE:     csr_rd_data_Q102H = csr_state.scause;
            n2l_pkg::CSR_STVAL:      csr_rd_data_Q102H = csr_state.stval;
            n2l_pkg::CSR_SATP:       csr_rd_data_Q102H = csr_state.satp;

            // Unprivileged aliases: cycle/instret are read-only views of the
            // machine counters, time/timeh of the platform's mtime
            n2l_pkg::CSR_CYCLE:   csr_rd_data_Q102H = csr_state.mcycle;
            n2l_pkg::CSR_CYCLEH:  csr_rd_data_Q102H = csr_state.mcycleh;
            n2l_pkg::CSR_TIME:    csr_rd_data_Q102H = mtime[31:0];
            n2l_pkg::CSR_TIMEH:   csr_rd_data_Q102H = mtime[63:32];
            n2l_pkg::CSR_INSTRET:                   csr_rd_data_Q102H = csr_state.minstret;
            n2l_pkg::CSR_INSTRETH:                  csr_rd_data_Q102H = csr_state.minstreth;
            default: begin
                csr_addr_implemented_Q102H =
                    n2l_pkg::csr_addr_hpm_counter(csr_req_Q102H.addr) ||
                    n2l_pkg::csr_addr_hpm_alias(csr_req_Q102H.addr) ||
                    n2l_pkg::csr_addr_hpm_event(csr_req_Q102H.addr);
                for (int i = 0; i < 4; i++) begin
                    if ((csr_req_Q102H.addr == (12'hb03 + 12'(i))) ||
                        (csr_req_Q102H.addr == (12'hc03 + 12'(i))))
                        csr_rd_data_Q102H = hpm_count[i][31:0];
                    if ((csr_req_Q102H.addr == (12'hb83 + 12'(i))) ||
                        (csr_req_Q102H.addr == (12'hc83 + 12'(i))))
                        csr_rd_data_Q102H = hpm_count[i][63:32];
                    if (csr_req_Q102H.addr == (12'h323 + 12'(i)))
                        csr_rd_data_Q102H = 32'(pmon_cfg[i].event_sel);
                end
            end
        endcase
    end

    // Read-modify-write value before the per-register WARL legalization
    always_comb begin
        unique case (csr_req_Q102H.op)
            n2l_pkg::CSR_OP_WRITE: csr_write_value_Q102H = csr_req_Q102H.wr_data;
            n2l_pkg::CSR_OP_SET:   csr_write_value_Q102H = csr_rmw_base_Q102H |
                                                          csr_req_Q102H.wr_data;
            n2l_pkg::CSR_OP_CLEAR: csr_write_value_Q102H = csr_rmw_base_Q102H &
                                                          ~csr_req_Q102H.wr_data;
            default:              csr_write_value_Q102H = csr_rmw_base_Q102H;
        endcase
    end

    // Stored mstatus after a write through mstatus (every writable field,
    // MPP legalized over {U, S, M}) or through the sstatus view (only the
    // supervisor fields change; "The sstatus register is a subset of the
    // mstatus register")
    always_comb begin
        if (csr_req_Q102H.addr == n2l_pkg::CSR_SSTATUS) begin
            mstatus_write_Q102H = (csr_state.mstatus & ~n2l_pkg::CSR_SSTATUS_WR_MASK) |
                                  (csr_write_value_Q102H & n2l_pkg::CSR_SSTATUS_WR_MASK);
        end else begin
            mstatus_write_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_MSTATUS_WR_MASK;
            mstatus_write_Q102H[n2l_pkg::CSR_MSTATUS_MPP_MSB:n2l_pkg::CSR_MSTATUS_MPP_LSB] =
                n2l_pkg::csr_legalize_mpp(
                    csr_write_value_Q102H[n2l_pkg::CSR_MSTATUS_MPP_MSB:n2l_pkg::CSR_MSTATUS_MPP_LSB]);
        end
    end

    // mie after a write through mie or through the sie view (only the bits
    // delegated by mideleg change); stored mip after a write through mip (the
    // supervisor pending bits) or through sip (only a delegated SSIP)
    assign mie_write_Q102H = (csr_req_Q102H.addr == n2l_pkg::CSR_SIE)
        ? ((csr_state.mie & ~csr_state.mideleg) | (csr_write_value_Q102H & csr_state.mideleg))
        : (csr_write_value_Q102H & n2l_pkg::CSR_MIE_WR_MASK);
    assign mip_write_Q102H = (csr_req_Q102H.addr == n2l_pkg::CSR_SIP)
        ? ((csr_state.mip & ~(csr_state.mideleg & (32'h1 << n2l_pkg::CSR_MIP_SSIP_BIT))) |
           (csr_write_value_Q102H & csr_state.mideleg & (32'h1 << n2l_pkg::CSR_MIP_SSIP_BIT)))
        : (csr_write_value_Q102H & n2l_pkg::CSR_MIP_WR_MASK);

    // WARL legalization: the value that lands and is reported in the retire
    // record. A view register (sstatus, sie, sip) reports the landing value of
    // its backing register, which is what the golden model logs. Fixed-value
    // registers (misa, mstatush, senvcfg, menvcfg/h) keep their read value so
    // a legal write is architecturally a no-op.
    always_comb begin
        unique case (csr_req_Q102H.addr)
            n2l_pkg::CSR_MSTATUS, n2l_pkg::CSR_SSTATUS:
                csr_write_legal_Q102H = n2l_pkg::csr_mstatus_read(mstatus_write_Q102H);
            n2l_pkg::CSR_MIE, n2l_pkg::CSR_SIE:
                csr_write_legal_Q102H = mie_write_Q102H;
            // The reported value is the mip view after the write: lines for the
            // machine bits, the landed software bit OR the S line for SEIP
            n2l_pkg::CSR_MIP, n2l_pkg::CSR_SIP: begin
                csr_write_legal_Q102H = mip_write_Q102H;
                csr_write_legal_Q102H[n2l_pkg::CSR_MIP_MSIP_BIT] = irq_lines_q.sw_irq;
                csr_write_legal_Q102H[n2l_pkg::CSR_MIP_MTIP_BIT] = irq_lines_q.timer_irq;
                csr_write_legal_Q102H[n2l_pkg::CSR_MIP_SEIP_BIT] =
                    mip_write_Q102H[n2l_pkg::CSR_MIP_SEIP_BIT] | irq_lines_q.s_ext_irq;
                csr_write_legal_Q102H[n2l_pkg::CSR_MIP_MEIP_BIT] = irq_lines_q.ext_irq;
            end
            n2l_pkg::CSR_MEDELEG:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_MEDELEG_WR_MASK;
            n2l_pkg::CSR_MIDELEG:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_MIDELEG_WR_MASK;
            n2l_pkg::CSR_MTVEC:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_MTVEC_WR_MASK;
            n2l_pkg::CSR_MCOUNTEREN:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_MCOUNTEREN_WR_MASK;
            n2l_pkg::CSR_MCOUNTINHIBIT:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_MCOUNTINHIBIT_WR_MASK;
            n2l_pkg::CSR_MSCRATCH:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_MSCRATCH_WR_MASK;
            n2l_pkg::CSR_MEPC:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_MEPC_WR_MASK;
            n2l_pkg::CSR_MCAUSE:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_MCAUSE_WR_MASK;
            n2l_pkg::CSR_MTVAL:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_MTVAL_WR_MASK;
            n2l_pkg::CSR_STVEC:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_STVEC_WR_MASK;
            n2l_pkg::CSR_SCOUNTEREN:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_SCOUNTEREN_WR_MASK;
            n2l_pkg::CSR_SSCRATCH:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_SSCRATCH_WR_MASK;
            n2l_pkg::CSR_SEPC:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_SEPC_WR_MASK;
            n2l_pkg::CSR_SCAUSE:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_SCAUSE_WR_MASK;
            n2l_pkg::CSR_STVAL:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_STVAL_WR_MASK;
            // MODE and PPN land, ASID reads zero (single address space)
            n2l_pkg::CSR_SATP:
                csr_write_legal_Q102H = csr_write_value_Q102H & n2l_pkg::CSR_SATP_WR_MASK;
            n2l_pkg::CSR_N2L_LFSR:
                csr_write_legal_Q102H = (csr_write_value_Q102H == '0)
                    ? n2l_pkg::CSR_N2L_LFSR_RESET : csr_write_value_Q102H;
            n2l_pkg::CSR_MCYCLE, n2l_pkg::CSR_MCYCLEH,
            n2l_pkg::CSR_MINSTRET, n2l_pkg::CSR_MINSTRETH:
                csr_write_legal_Q102H = csr_write_value_Q102H;
            default: begin
                csr_write_legal_Q102H = csr_rd_data_Q102H;
                if (n2l_pkg::csr_addr_hpm_counter(csr_req_Q102H.addr) &&
                    (csr_req_Q102H.addr[4:0] <= 5'd6))
                    csr_write_legal_Q102H = csr_write_value_Q102H;
                if (n2l_pkg::csr_addr_hpm_event(csr_req_Q102H.addr) &&
                    (csr_req_Q102H.addr[4:0] <= 5'd6))
                    csr_write_legal_Q102H = 32'(n2l_pkg::pmon_legal_event(csr_write_value_Q102H));
            end
        endcase
    end

    // Legality ("CSR Address Mapping Conventions"): a write to an
    // address-encoded read-only CSR (bits [11:10] == 11), any access to an
    // unimplemented address, or an access from a privilege level below the
    // one encoded in bits [9:8] is an illegal instruction. The unprivileged
    // counter aliases additionally need the CY/TM/IR bit of mcounteren below
    // M and of scounteren in U ("Counter-Enable Registers").
    assign csr_addr_read_only_Q102H =
        csr_req_Q102H.addr[n2l_pkg::CSR_ADDR_READ_ONLY_MSB:n2l_pkg::CSR_ADDR_READ_ONLY_LSB] ==
        n2l_pkg::CSR_ADDR_READ_ONLY;
    assign csr_priv_insufficient_Q102H =
        csr_req_Q102H.addr[n2l_pkg::CSR_ADDR_PRIV_MSB:n2l_pkg::CSR_ADDR_PRIV_LSB] > csr_state.priv;
    assign csr_counter_alias_denied_Q102H =
        n2l_pkg::csr_addr_counter_alias(csr_req_Q102H.addr) &&
        ((!priv_machine_Q102H &&
          !csr_state.mcounteren[csr_req_Q102H.addr[n2l_pkg::CSR_COUNTEREN_INDEX_W-1:0]]) ||
         (priv_user_Q102H &&
          !csr_state.scounteren[csr_req_Q102H.addr[n2l_pkg::CSR_COUNTEREN_INDEX_W-1:0]]));
    // satp from S traps under mstatus.TVM ("Virtualization Support in mstatus
    // Register": "attempts to read or write the satp CSR ... while executing
    // in S-mode will raise an illegal-instruction exception")
    assign csr_satp_tvm_denied_Q102H =
        (csr_req_Q102H.addr == n2l_pkg::CSR_SATP) && priv_supervisor_Q102H &&
        csr_state.mstatus[n2l_pkg::CSR_MSTATUS_TVM_BIT];
    assign csr_access_illegal_Q102H =
        csr_req_valid_Q102H &&
        (!csr_addr_implemented_Q102H ||
         (csr_req_Q102H.write_en && csr_addr_read_only_Q102H) ||
         csr_priv_insufficient_Q102H ||
         csr_counter_alias_denied_Q102H ||
         csr_satp_tvm_denied_Q102H);
    // An interrupted slot performs no CSR write: it retires as the trap
    assign csr_write_accepted_Q102H = csr_req_valid_Q102H && csr_req_Q102H.write_en &&
                                      !csr_access_illegal_Q102H && !irq_take_Q102H;

    // PRIV instruction legality by privilege ("Trap-Return Instructions",
    // "Wait for Interrupt", "Virtualization Support in mstatus Register"):
    // mret only in M; sret in M or in S unless TSR; wfi in M, in S unless TW
    // (the bounded time limit is zero), never in U while S is implemented;
    // sfence.vma in M, in S unless TVM ("attempts to execute an SFENCE.VMA
    // ... while executing in S-mode will raise an illegal-instruction
    // exception"), never in U
    assign mret_illegal_Q102H = csr_trap_req_Q102H.mret && !priv_machine_Q102H;
    assign sret_illegal_Q102H = csr_trap_req_Q102H.sret &&
        (priv_user_Q102H ||
         (priv_supervisor_Q102H && csr_state.mstatus[n2l_pkg::CSR_MSTATUS_TSR_BIT]));
    assign wfi_illegal_Q102H = csr_trap_req_Q102H.wfi &&
        (priv_user_Q102H ||
         (priv_supervisor_Q102H && csr_state.mstatus[n2l_pkg::CSR_MSTATUS_TW_BIT]));
    assign sfence_vma_illegal_Q102H = csr_trap_req_Q102H.sfence_vma &&
        (priv_user_Q102H ||
         (priv_supervisor_Q102H && csr_state.mstatus[n2l_pkg::CSR_MSTATUS_TVM_BIT]));
    assign priv_insn_illegal_Q102H = mret_illegal_Q102H || sret_illegal_Q102H ||
                                     wfi_illegal_Q102H || sfence_vma_illegal_Q102H;
    assign illegal_trap_Q102H = csr_trap_req_Q102H.illegal_instruction ||
                                csr_access_illegal_Q102H || priv_insn_illegal_Q102H;
    assign synchronous_trap_Q102H = illegal_trap_Q102H ||
                                    csr_trap_req_Q102H.exception;
    // rv_exe ranks every non-illegal cause and never raises `exception` on an
    // illegal decode except for a fetch fault, which the spec ranks above the
    // illegal instruction it would otherwise decode as; so the ranked
    // exception wins here and illegal (cause 2, mtval = instruction) is the
    // fallback
    assign synchronous_cause_Q102H = csr_trap_req_Q102H.exception
        ? csr_trap_req_Q102H.exception_cause
        : n2l_pkg::CSR_MCAUSE_ILLEGAL_INSTRUCTION;
    // The pinned spec does not rank an interrupt against the synchronous
    // exceptions of the instruction it lands on (Table 106 ranks exceptions
    // only; 3.1.9 only orders M-mode interrupts above lower-privilege ones
    // and bounds their acceptance latency). This core takes the pending
    // enabled interrupt on the un-retired slot before that instruction
    // executes, so the instruction has no exception to report; it re-executes
    // after mret and raises it then. This matches Spike, which checks pending
    // interrupts before executing each instruction. mtval is recorded as 0
    assign trap_Q102H = irq_take_Q102H || synchronous_trap_Q102H;
    assign trap_cause_Q102H = irq_take_Q102H ? csr_irq_Q102H.cause : synchronous_cause_Q102H;
    assign trap_value_Q102H = irq_take_Q102H ? '0 :
        csr_trap_req_Q102H.exception ? csr_trap_req_Q102H.exception_value :
                                       csr_trap_req_Q102H.instruction;
    // An interrupted or illegal xRET does not return; a legal one interrupted
    // here re-executes after the handler
    assign mret_Q102H = csr_trap_req_Q102H.mret && !irq_take_Q102H && !mret_illegal_Q102H;
    assign sret_Q102H = csr_trap_req_Q102H.sret && !irq_take_Q102H && !sret_illegal_Q102H;
    // Trap destination ("Machine Trap Delegation (medeleg and mideleg)
    // Registers"): a synchronous cause whose medeleg bit is set is taken in
    // S when it occurs in S or U ("traps may be taken horizontally"), never
    // when it occurs in M ("Traps never transition from a more-privileged
    // mode to a less-privileged mode"); an accepted interrupt is routed by the
    // level that published it (irq_to_supervisor_Q102H below)
    assign synchronous_delegated_Q102H = !priv_machine_Q102H &&
                                         csr_state.medeleg[synchronous_cause_Q102H[4:0]];
    assign trap_delegated_Q102H = irq_take_Q102H ? irq_to_supervisor_Q102H
                                                 : synchronous_delegated_Q102H;

    assign csr_resp_Q102H.rd_data = csr_rd_data_Q102H;
    assign csr_resp_Q102H.wr_data = csr_write_legal_Q102H;
    assign csr_resp_Q102H.illegal = csr_access_illegal_Q102H;
    assign csr_resp_Q102H.trap = trap_Q102H;
    assign csr_resp_Q102H.trap_cause = trap_Q102H ? trap_cause_Q102H : '0;
    assign csr_resp_Q102H.redirect = trap_Q102H || mret_Q102H || sret_Q102H;
    // A trap enters the vector of the level it is taken in (stvec when
    // delegated, mtvec otherwise): BASE for a synchronous cause in both
    // modes, BASE + 4 * code for an interrupt when vectored
    // (csr_trap_target); mret returns to mepc and sret to sepc
    assign csr_resp_Q102H.redirect_pc = trap_Q102H
        ? n2l_pkg::csr_trap_target(trap_delegated_Q102H ? csr_state.stvec : csr_state.mtvec,
                                  trap_cause_Q102H)
        : sret_Q102H ? {csr_state.sepc[n2l_pkg::RV_ADDR_W-1:2], 2'b00}
                     : {csr_state.mepc[n2l_pkg::RV_ADDR_W-1:2], 2'b00};
    assign csr_resp_Q102H.priv = csr_state.priv;

    //----------------------------------------------------------
    // Translation context for the Q102H data access
    //----------------------------------------------------------

    // Loads and stores are translated as though the privilege were MPP while
    // MPRV is set ("Memory Privilege in mstatus Register"); Sv32 applies only
    // below M ("satp.MODE ... Bare: no translation or protection", and M-mode
    // accesses are never translated unless MPRV names a lower mode)
    assign mmu_eff_priv_Q102H = csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPRV_BIT]
        ? n2l_pkg::t_priv'(csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPP_MSB:n2l_pkg::CSR_MSTATUS_MPP_LSB])
        : csr_state.priv;
    assign csr_mmu_Q102H.eff_priv = mmu_eff_priv_Q102H;
    assign csr_mmu_Q102H.enable   = csr_state.satp[n2l_pkg::CSR_SATP_MODE_BIT] &&
                                    (mmu_eff_priv_Q102H != n2l_pkg::PRIV_MACHINE);
    // Fetches are translated at the current privilege ("Instruction
    // address-translation and protection are unaffected by the setting of
    // MPRV.", "Memory Privilege in mstatus Register"), so an M-mode handler
    // entered from a paged S runs untranslated at once
    assign csr_mmu_Q102H.fetch_enable = csr_state.satp[n2l_pkg::CSR_SATP_MODE_BIT] &&
                                        !priv_machine_Q102H;
    assign csr_mmu_Q102H.fetch_user   = priv_user_Q102H;
    assign csr_mmu_Q102H.ppn      = csr_state.satp[n2l_pkg::CSR_SATP_PPN_MSB:n2l_pkg::CSR_SATP_PPN_LSB];
    assign csr_mmu_Q102H.sum      = csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SUM_BIT];
    assign csr_mmu_Q102H.mxr      = csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MXR_BIT];

    //----------------------------------------------------------
    // Interrupt pending summary and wfi wake-up for rv_ctrl
    //----------------------------------------------------------

    // An interrupt traps to M when the current mode is below M or M with
    // mstatus.MIE set, its bit is set in mip and mie, and it is not delegated
    // by mideleg ("Machine Interrupt (mip and mie) Registers"); a delegated
    // interrupt traps to S when the current mode is U or S with mstatus.SIE
    // set ("Supervisor Interrupt (sip and sie) Registers": sip and sie are
    // the delegated bits of mip and mie) and is masked in M ("Delegated
    // interrupts result in the interrupt being masked at the delegator
    // privilege level")
    assign irq_machine_enable_Q102H = !priv_machine_Q102H ||
                                      csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MIE_BIT];
    assign irq_supervisor_enable_Q102H = priv_user_Q102H ||
        (priv_supervisor_Q102H && csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SIE_BIT]);
    assign irq_machine_pending_Q102H = mip_Q102H & csr_state.mie & ~csr_state.mideleg &
        {n2l_pkg::RV_XLEN{irq_machine_enable_Q102H}};
    assign irq_supervisor_pending_Q102H = mip_Q102H & csr_state.mie & csr_state.mideleg &
        {n2l_pkg::RV_XLEN{irq_supervisor_enable_Q102H}};
    // M-level interrupts are served before S-level ones ("Interrupts for
    // higher privilege modes must be serviced before interrupts for lower
    // privilege modes"); within a level csr_irq_rank orders MEI > MSI > MTI
    // > SEI > SSI > STI
    assign irq_to_supervisor_Q102H = (irq_machine_pending_Q102H == '0) &&
                                     (irq_supervisor_pending_Q102H != '0);
    assign csr_irq_Q102H.pending = (irq_machine_pending_Q102H != '0) || irq_to_supervisor_Q102H;
    assign csr_irq_Q102H.cause = n2l_pkg::csr_irq_rank(
        irq_to_supervisor_Q102H ? irq_supervisor_pending_Q102H : irq_machine_pending_Q102H);
    // wfi completes when an interrupt enabled in mie is pending, whatever
    // mstatus.MIE/SIE and mideleg say (spec "Wait for Interrupt": "the hart
    // must resume if a locally enabled interrupt becomes pending, even if it
    // has been delegated to a less-privileged mode"), or when mie is zero so
    // nothing could ever end the wait
    assign csr_irq_Q102H.wfi_wakeup = |(mip_Q102H & csr_state.mie) || (csr_state.mie == '0);

    //----------------------------------------------------------
    // State updates
    //----------------------------------------------------------

    assign lfsr_feedback = csr_state.n2l_lfsr[n2l_pkg::CSR_N2L_LFSR_TAP_31] ^
                           csr_state.n2l_lfsr[n2l_pkg::CSR_N2L_LFSR_TAP_21] ^
                           csr_state.n2l_lfsr[n2l_pkg::CSR_N2L_LFSR_TAP_1] ^
                           csr_state.n2l_lfsr[n2l_pkg::CSR_N2L_LFSR_TAP_0];

    always_comb begin
        next_csr_state = csr_state;

        // Cycle counting continues during stalls and debug hold. Retired
        // instruction counting advances only for non-trap commit events. A
        // counter-file writer retiring this cycle is not counted (spec 3.1.10).
        next_mcycle = mcycle;
        if (!csr_state.mcountinhibit[n2l_pkg::CSR_MCOUNTINHIBIT_CY_BIT] &&
            !mcycle_write_Q104H)
            next_mcycle = mcycle + 64'd1;
        next_minstret = minstret;
        if (!csr_state.mcountinhibit[n2l_pkg::CSR_MCOUNTINHIBIT_IR_BIT] &&
            retire_valid_Q105H && !retire_Q105H.trap && !minstret_write_Q104H)
            next_minstret = minstret + 64'd1;

        next_csr_state.mcycle = next_mcycle[31:0];
        next_csr_state.mcycleh = next_mcycle[63:32];
        next_csr_state.minstret = next_minstret[31:0];
        next_csr_state.minstreth = next_minstret[63:32];
        next_csr_state.n2l_lfsr = {csr_state.n2l_lfsr[30:0], lfsr_feedback};

        // Accepted Q102H software writes; the counter file is handled at
        // retirement below, and misa/mstatush/senvcfg/menvcfg have no
        // writable field. The views land in their backing register.
        if (csr_write_accepted_Q102H) begin
            unique case (csr_req_Q102H.addr)
                n2l_pkg::CSR_MSTATUS,
                n2l_pkg::CSR_SSTATUS:       next_csr_state.mstatus = mstatus_write_Q102H;
                n2l_pkg::CSR_MIE,
                n2l_pkg::CSR_SIE:           next_csr_state.mie = mie_write_Q102H;
                n2l_pkg::CSR_MIP,
                n2l_pkg::CSR_SIP:           next_csr_state.mip = mip_write_Q102H;
                n2l_pkg::CSR_MEDELEG:       next_csr_state.medeleg = csr_write_legal_Q102H;
                n2l_pkg::CSR_MIDELEG:       next_csr_state.mideleg = csr_write_legal_Q102H;
                n2l_pkg::CSR_MTVEC:         next_csr_state.mtvec = csr_write_legal_Q102H;
                n2l_pkg::CSR_MCOUNTEREN:    next_csr_state.mcounteren = csr_write_legal_Q102H;
                n2l_pkg::CSR_MSCRATCH:      next_csr_state.mscratch = csr_write_legal_Q102H;
                n2l_pkg::CSR_MEPC:          next_csr_state.mepc = csr_write_legal_Q102H;
                n2l_pkg::CSR_MCAUSE:        next_csr_state.mcause = csr_write_legal_Q102H;
                n2l_pkg::CSR_MTVAL:         next_csr_state.mtval = csr_write_legal_Q102H;
                n2l_pkg::CSR_STVEC:         next_csr_state.stvec = csr_write_legal_Q102H;
                n2l_pkg::CSR_SCOUNTEREN:    next_csr_state.scounteren = csr_write_legal_Q102H;
                n2l_pkg::CSR_SSCRATCH:      next_csr_state.sscratch = csr_write_legal_Q102H;
                n2l_pkg::CSR_SEPC:          next_csr_state.sepc = csr_write_legal_Q102H;
                n2l_pkg::CSR_SCAUSE:        next_csr_state.scause = csr_write_legal_Q102H;
                n2l_pkg::CSR_STVAL:         next_csr_state.stval = csr_write_legal_Q102H;
                n2l_pkg::CSR_SATP:          next_csr_state.satp = csr_write_legal_Q102H;
                n2l_pkg::CSR_N2L_LFSR:     next_csr_state.n2l_lfsr = csr_write_legal_Q102H;
                default: begin end
            endcase
        end

        // Counter-file writes land with the committed (already legalized)
        // retire record and win over this cycle's automatic increment. The
        // mcountinhibit writer itself still counts under the old inhibit.
        if (counter_write_Q104H) begin
            unique case (retire_Q105H.csr_addr)
                n2l_pkg::CSR_MCOUNTINHIBIT: next_csr_state.mcountinhibit = retire_Q105H.csr_wdata;
                n2l_pkg::CSR_MCYCLE:        next_csr_state.mcycle = retire_Q105H.csr_wdata;
                n2l_pkg::CSR_MCYCLEH:       next_csr_state.mcycleh = retire_Q105H.csr_wdata;
                n2l_pkg::CSR_MINSTRET:      next_csr_state.minstret = retire_Q105H.csr_wdata;
                n2l_pkg::CSR_MINSTRETH:     next_csr_state.minstreth = retire_Q105H.csr_wdata;
                default: begin end
            endcase
        end

        // mret pops the machine stack ("Trap-Return Instructions",
        // "Privilege and Global Interrupt-Enable Stack in mstatus register"):
        // MIE <= MPIE, MPIE <= 1, privilege <= MPP, MPP <= U (the least
        // privileged supported mode), and MPRV <= 0 when leaving M
        if (mret_Q102H) begin
            next_csr_state.priv = n2l_pkg::t_priv'(
                csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPP_MSB:n2l_pkg::CSR_MSTATUS_MPP_LSB]);
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MIE_BIT] =
                csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPIE_BIT];
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPIE_BIT] = 1'b1;
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPP_MSB:n2l_pkg::CSR_MSTATUS_MPP_LSB] =
                n2l_pkg::CSR_MSTATUS_MPP_USER;
            if (csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPP_MSB:n2l_pkg::CSR_MSTATUS_MPP_LSB] !=
                n2l_pkg::CSR_MSTATUS_MPP_MACHINE)
                next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPRV_BIT] = 1'b0;
        end

        // sret pops the supervisor stack the same way: SIE <= SPIE,
        // SPIE <= 1, privilege <= SPP (S or U), SPP <= U; the new mode is
        // always below M, so MPRV <= 0
        if (sret_Q102H) begin
            next_csr_state.priv = csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SPP_BIT]
                ? n2l_pkg::PRIV_SUPERVISOR : n2l_pkg::PRIV_USER;
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SIE_BIT] =
                csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SPIE_BIT];
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SPIE_BIT] = 1'b1;
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SPP_BIT] = 1'b0;
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPRV_BIT] = 1'b0;
        end

        // A trap (interrupt or synchronous) has final priority over an
        // instruction-local CSR effect: capture the exact trap context in
        // the registers of the level it is taken in and push that level's
        // stack ("Privilege and Global Interrupt-Enable Stack in mstatus
        // register"). Delegated: sepc/scause/stval, SPIE <= SIE, SIE <= 0,
        // SPP <= the privilege the trap came from (S or U), enter S; "The
        // mcause, mepc, and mtval registers and the MPP and MPIE fields of
        // mstatus are not written". Otherwise: mepc/mcause/mtval,
        // MPIE <= MIE, MIE <= 0, MPP <= the privilege the trap came from,
        // enter M
        if (trap_Q102H && trap_delegated_Q102H) begin
            next_csr_state.priv = n2l_pkg::PRIV_SUPERVISOR;
            next_csr_state.sepc = {csr_trap_req_Q102H.pc[31:2], 2'b00};
            next_csr_state.scause = trap_cause_Q102H;
            next_csr_state.stval = trap_value_Q102H;
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SPIE_BIT] =
                csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SIE_BIT];
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SIE_BIT] = 1'b0;
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_SPP_BIT] = priv_supervisor_Q102H;
        end else if (trap_Q102H) begin
            next_csr_state.priv = n2l_pkg::PRIV_MACHINE;
            next_csr_state.mepc = {csr_trap_req_Q102H.pc[31:2], 2'b00};
            next_csr_state.mcause = trap_cause_Q102H;
            next_csr_state.mtval = trap_value_Q102H;
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPIE_BIT] =
                csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MIE_BIT];
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MIE_BIT] = 1'b0;
            next_csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPP_MSB:n2l_pkg::CSR_MSTATUS_MPP_LSB] =
                csr_state.priv;
        end
    end

    `N2A_DFF_RST_VAL(csr_state, next_csr_state, clk, rst, n2l_pkg::CSR_STATE_RESET_VALUE)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR(csr_request_known_when_valid, clk, rst,
                 csr_req_valid_Q102H |-> !$isunknown(csr_req_Q102H))
    `N2A_ASSERT_ERROR_KNOWN(csr_irq_lines_known, clk, rst, irq_lines)
    `N2A_ASSERT_ERROR(csr_redirect_target_known, clk, rst,
                 csr_resp_Q102H.redirect |->
                     !$isunknown(csr_resp_Q102H.redirect_pc))
    `N2A_ASSERT_ERROR(csr_redirect_target_aligned, clk, rst,
                 csr_resp_Q102H.redirect |->
                     (csr_resp_Q102H.redirect_pc[1:0] == 2'b00))
    `N2A_ASSERT_ERROR(csr_mcountinhibit_masked, clk, rst,
                 (csr_state.mcountinhibit & ~n2l_pkg::CSR_MCOUNTINHIBIT_WR_MASK) == '0)
    // A retiring counter-file write is never a trap and never counted
    `N2A_ASSERT_ERROR(csr_counter_write_is_committed, clk, rst,
                 counter_write_Q104H |-> !retire_Q105H.trap)
    // rv_ctrl replays a counter-file access until every older instruction has
    // retired, so a Q102H counter-file request never overlaps a retire event
    `N2A_ASSERT_ERROR_NEVER(csr_counter_access_overlaps_retire, clk, rst,
                       csr_req_valid_Q102H && retire_valid_Q105H &&
                       n2l_pkg::csr_addr_counter_file(csr_req_Q102H.addr))
    // Only writable mstatus fields are stored, MPP and the privilege register
    // only ever hold a supported mode
    `N2A_ASSERT_ERROR(csr_mstatus_warl, clk, rst,
                 (csr_state.mstatus & ~n2l_pkg::CSR_MSTATUS_WR_MASK) == '0)
    `N2A_ASSERT_ERROR(csr_mstatus_mpp_supported, clk, rst,
                 csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPP_MSB:n2l_pkg::CSR_MSTATUS_MPP_LSB] !=
                     n2l_pkg::CSR_MSTATUS_MPP_RESERVED)
    `N2A_ASSERT_ERROR(csr_priv_supported, clk, rst,
                 csr_state.priv != n2l_pkg::PRIV_RESERVED)
    `N2A_ASSERT_ERROR(csr_mie_masked, clk, rst,
                 (csr_state.mie & ~n2l_pkg::CSR_MIE_WR_MASK) == '0)
    `N2A_ASSERT_ERROR(csr_satp_asid_zero, clk, rst,
                 (csr_state.satp & ~n2l_pkg::CSR_SATP_WR_MASK) == '0)
    // Translation is never enabled for an M-mode access, and the effective
    // privilege is a supported level
    `N2A_ASSERT_ERROR_NEVER(csr_mmu_enabled_in_machine, clk, rst,
                       csr_mmu_Q102H.enable && (csr_mmu_Q102H.eff_priv == n2l_pkg::PRIV_MACHINE))
    `N2A_ASSERT_ERROR(csr_mmu_eff_priv_supported, clk, rst,
                 csr_mmu_Q102H.eff_priv != n2l_pkg::PRIV_RESERVED)
    `N2A_ASSERT_ERROR(csr_mmu_enable_needs_sv32, clk, rst,
                 (csr_mmu_Q102H.enable || csr_mmu_Q102H.fetch_enable) |->
                     csr_state.satp[n2l_pkg::CSR_SATP_MODE_BIT])
    // A fetch is never translated in M, and MPRV never steers it: without
    // MPRV the two enables agree
    `N2A_ASSERT_ERROR_NEVER(csr_fetch_translated_in_machine, clk, rst,
                       csr_mmu_Q102H.fetch_enable && priv_machine_Q102H)
    `N2A_ASSERT_ERROR(csr_fetch_enable_follows_priv_without_mprv, clk, rst,
                 !csr_state.mstatus[n2l_pkg::CSR_MSTATUS_MPRV_BIT] |->
                     (csr_mmu_Q102H.fetch_enable == csr_mmu_Q102H.enable))
    `N2A_ASSERT_ERROR(csr_mip_masked, clk, rst,
                 (csr_state.mip & ~n2l_pkg::CSR_MIP_WR_MASK) == '0)
    `N2A_ASSERT_ERROR(csr_mideleg_masked, clk, rst,
                 (csr_state.mideleg & ~n2l_pkg::CSR_MIDELEG_WR_MASK) == '0)
    `N2A_ASSERT_ERROR(csr_medeleg_masked, clk, rst,
                 (csr_state.medeleg & ~n2l_pkg::CSR_MEDELEG_WR_MASK) == '0)
    `N2A_ASSERT_ERROR(csr_mtvec_mode_bit1_zero, clk, rst,
                 (csr_state.mtvec & ~n2l_pkg::CSR_MTVEC_WR_MASK) == '0)
    `N2A_ASSERT_ERROR(csr_stvec_mode_bit1_zero, clk, rst,
                 (csr_state.stvec & ~n2l_pkg::CSR_STVEC_WR_MASK) == '0)
    `N2A_ASSERT_ERROR(csr_mepc_aligned, clk, rst,
                 (csr_state.mepc & ~n2l_pkg::CSR_MEPC_WR_MASK) == '0)
    `N2A_ASSERT_ERROR(csr_sepc_aligned, clk, rst,
                 (csr_state.sepc & ~n2l_pkg::CSR_SEPC_WR_MASK) == '0)
    `N2A_ASSERT_ERROR(csr_irq_cause_is_interrupt, clk, rst,
                 csr_irq_Q102H.pending |->
                     csr_irq_Q102H.cause[n2l_pkg::CSR_MCAUSE_INTERRUPT_BIT])
    // A synchronous trap and a legal xRET never arrive in the same Q102H
    // slot, and an instruction is at most one of mret/sret
    `N2A_ASSERT_ERROR_NEVER(csr_trap_and_xret_collide, clk, rst,
                       synchronous_trap_Q102H && (mret_Q102H || sret_Q102H))
    `N2A_ASSERT_ERROR_NEVER(csr_mret_and_sret_collide, clk, rst,
                       csr_trap_req_Q102H.mret && csr_trap_req_Q102H.sret)
    // A non-delegated trap enters M, a delegated one enters S, and no trap
    // taken in M is ever delegated ("Traps never transition from a
    // more-privileged mode to a less-privileged mode"); a legal sret always
    // lands below M
    `N2A_ASSERT_ERROR(csr_trap_enters_machine, clk, rst,
                 (trap_Q102H && !trap_delegated_Q102H) |=>
                     (csr_state.priv == n2l_pkg::PRIV_MACHINE))
    `N2A_ASSERT_ERROR(csr_delegated_trap_enters_supervisor, clk, rst,
                 (trap_Q102H && trap_delegated_Q102H) |=>
                     (csr_state.priv == n2l_pkg::PRIV_SUPERVISOR))
    `N2A_ASSERT_ERROR_NEVER(csr_trap_delegated_from_machine, clk, rst,
                       trap_Q102H && trap_delegated_Q102H && priv_machine_Q102H)
    // The published interrupt is routed by its own mideleg bit, and a
    // delegated one is never published while in M (masked at the delegator)
    `N2A_ASSERT_ERROR(csr_irq_route_matches_mideleg, clk, rst,
                 csr_irq_Q102H.pending |->
                     (csr_state.mideleg[csr_irq_Q102H.cause[4:0]] == irq_to_supervisor_Q102H))
    `N2A_ASSERT_ERROR_NEVER(csr_delegated_irq_published_in_machine, clk, rst,
                       priv_machine_Q102H && csr_irq_Q102H.pending && irq_to_supervisor_Q102H)
    `N2A_ASSERT_ERROR(csr_sret_leaves_machine, clk, rst,
                 sret_Q102H |=> (csr_state.priv != n2l_pkg::PRIV_MACHINE))
    // A privilege-illegal PRIV instruction traps as illegal instruction with
    // the instruction bits and never returns
    `N2A_ASSERT_ERROR(csr_priv_insn_illegal_traps, clk, rst,
                 priv_insn_illegal_Q102H |->
                     (csr_resp_Q102H.trap && !mret_Q102H && !sret_Q102H &&
                      (irq_take_Q102H ||
                       ((trap_cause_Q102H == n2l_pkg::CSR_MCAUSE_ILLEGAL_INSTRUCTION) &&
                        (trap_value_Q102H == csr_trap_req_Q102H.instruction)))))
    // An accepted interrupt is a published pending one, traps with its
    // interrupt cause, and never lets the slot write a CSR or return
    `N2A_ASSERT_ERROR(csr_irq_take_is_pending, clk, rst,
                 irq_take_Q102H |-> csr_irq_Q102H.pending)
    `N2A_ASSERT_ERROR(csr_irq_take_traps_with_interrupt_cause, clk, rst,
                 irq_take_Q102H |-> (csr_resp_Q102H.redirect && csr_resp_Q102H.trap &&
                                     n2l_pkg::csr_cause_is_taken_interrupt(csr_resp_Q102H.trap_cause) &&
                                     !csr_write_accepted_Q102H && !mret_Q102H && !sret_Q102H))
    // A ranked exception never arrives with a CSR-access illegality
    `N2A_ASSERT_ERROR_NEVER(csr_exception_and_csr_illegal_collide, clk, rst,
                       csr_trap_req_Q102H.exception && csr_access_illegal_Q102H)
    // Hardware writes only the synchronous codes this core raises
    `N2A_ASSERT_ERROR(csr_trap_cause_is_synchronous, clk, rst,
                 (synchronous_trap_Q102H && !irq_take_Q102H) |->
                     n2l_pkg::csr_cause_is_raised_exception(trap_cause_Q102H))

endmodule
