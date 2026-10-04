`include "src/common/rtl/macros.vh"

module n2d_rv32im_core (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        enable_i,
    input  logic        halt_request_i,
    input  logic        reset_pc_request_i,
    input  logic        resume_i,

    output logic        instruction_request_valid_o,
    input  logic        instruction_request_ready_i,
    output logic [31:0] instruction_request_address_o,
    input  logic        instruction_response_valid_i,
    input  logic [31:0] instruction_response_data_i,
    input  logic        instruction_response_error_i,

    output logic        data_request_valid_o,
    input  logic        data_request_ready_i,
    output logic        data_request_write_o,
    output logic [31:0] data_request_address_o,
    output logic [31:0] data_request_write_data_o,
    output logic [3:0]  data_request_byte_enable_o,
    input  logic        data_response_valid_i,
    input  logic [31:0] data_response_read_data_i,
    input  logic        data_response_error_i,

    output logic        observation_valid_o,
    output logic [63:0] observation_order_o,
    output logic [31:0] observation_pc_o,
    output logic [31:0] observation_instruction_o,
    output logic [31:0] observation_next_pc_o,
    output logic [4:0]  observation_rd_address_o,
    output logic        observation_rd_write_o,
    output logic [31:0] observation_rd_write_data_o,
    output logic        observation_memory_valid_o,
    output logic        observation_memory_write_o,
    output logic [31:0] observation_memory_address_o,
    output logic [31:0] observation_memory_read_data_o,
    output logic [31:0] observation_memory_write_data_o,
    output logic [3:0]  observation_memory_read_mask_o,
    output logic [3:0]  observation_memory_write_mask_o,
    output logic        observation_trap_o,
    output logic [31:0] observation_cause_o,
    output logic [31:0] observation_trap_value_o,
    output logic        halt_ack_o,

    // Performance monitor: platform event sources, one bit per event ID
    // (core/HAS.md "Performance monitor"), and the registered vector of all
    // events for direct observation by simulation harnesses.
    input  logic [127:0] pmon_platform_events_i,
    output logic [127:0] pmon_events_o
);
    typedef enum logic [2:0] {
        STATE_FETCH_REQUEST,
        STATE_FETCH_RESPONSE,
        STATE_EXECUTE,
        STATE_DATA_RESPONSE,
        STATE_DIVIDE,
        STATE_HALTED
    } state_t;

    localparam logic [6:0] OPCODE_LOAD     = 7'b0000011;
    localparam logic [6:0] OPCODE_MISC_MEM = 7'b0001111;
    localparam logic [6:0] OPCODE_OP_IMM   = 7'b0010011;
    localparam logic [6:0] OPCODE_AUIPC    = 7'b0010111;
    localparam logic [6:0] OPCODE_STORE    = 7'b0100011;
    localparam logic [6:0] OPCODE_OP       = 7'b0110011;
    localparam logic [6:0] OPCODE_LUI      = 7'b0110111;
    localparam logic [6:0] OPCODE_BRANCH   = 7'b1100011;
    localparam logic [6:0] OPCODE_JALR     = 7'b1100111;
    localparam logic [6:0] OPCODE_JAL      = 7'b1101111;
    localparam logic [6:0] OPCODE_SYSTEM   = 7'b1110011;

    // Machine-mode core state: sequencer, PC/instruction capture, divider,
    // CSRs, in-flight memory operation and the registered observation record.
    typedef struct packed {
        state_t                state;
        logic [31:0]           pc;
        logic [31:0]           instruction;
        logic [31:0]           instruction_pc;
        logic [63:0]           order;
        logic                  divide_ready;
        logic [31:0]           divide_quotient;
        logic [31:0]           divide_remainder;
        logic [31:0]           divide_divisor;
        logic [31:0]           divide_result;
        logic [4:0]            divide_count;
        logic                  divide_negative_quotient;
        logic                  divide_negative_remainder;
        logic [31:0]           mstatus;
        logic [31:0]           mtvec;
        logic [31:0]           mscratch;
        logic [31:0]           mepc;
        logic [31:0]           mcause;
        logic [31:0]           mtval;
        logic [63:0]           mcycle;
        logic [63:0]           minstret;
        logic                  memory_is_load;
        logic [2:0]            memory_funct3;
        logic [4:0]            memory_rd;
        logic [31:0]           memory_address;
        logic [31:0]           memory_write_data;
        logic [3:0]            memory_mask;
        logic [31:0]           memory_next_pc;
        logic                  observation_valid;
        logic [63:0]           observation_order;
        logic [31:0]           observation_pc;
        logic [31:0]           observation_instruction;
        logic [31:0]           observation_next_pc;
        logic [4:0]            observation_rd_address;
        logic                  observation_rd_write;
        logic [31:0]           observation_rd_write_data;
        logic                  observation_memory_valid;
        logic                  observation_memory_write;
        logic [31:0]           observation_memory_address;
        logic [31:0]           observation_memory_read_data;
        logic [31:0]           observation_memory_write_data;
        logic [3:0]            observation_memory_read_mask;
        logic [3:0]            observation_memory_write_mask;
        logic                  observation_trap;
        logic [31:0]           observation_cause;
        logic [31:0]           observation_trap_value;
    } regs_t;
    localparam regs_t REGS_RESET = '{
        state: STATE_FETCH_REQUEST,
        pc: 32'b0,
        instruction: 32'h0000_0013,
        instruction_pc: 32'b0,
        order: 64'b0,
        divide_ready: 1'b0,
        divide_quotient: '0,
        divide_remainder: '0,
        divide_divisor: '0,
        divide_result: '0,
        divide_count: '0,
        divide_negative_quotient: 1'b0,
        divide_negative_remainder: 1'b0,
        mstatus: 32'h0000_1800,
        mtvec: 32'b0,
        mscratch: 32'b0,
        mepc: 32'b0,
        mcause: 32'b0,
        mtval: 32'b0,
        mcycle: 64'b0,
        minstret: 64'b0,
        memory_is_load: 1'b0,
        memory_funct3: 3'b0,
        memory_rd: 5'b0,
        memory_address: 32'b0,
        memory_write_data: 32'b0,
        memory_mask: 4'b0,
        memory_next_pc: 32'b0,
        observation_valid: 1'b0,
        observation_order: 64'b0,
        observation_pc: 32'b0,
        observation_instruction: 32'b0,
        observation_next_pc: 32'b0,
        observation_rd_address: 5'b0,
        observation_rd_write: 1'b0,
        observation_rd_write_data: 32'b0,
        observation_memory_valid: 1'b0,
        observation_memory_write: 1'b0,
        observation_memory_address: 32'b0,
        observation_memory_read_data: 32'b0,
        observation_memory_write_data: 32'b0,
        observation_memory_read_mask: 4'b0,
        observation_memory_write_mask: 4'b0,
        observation_trap: 1'b0,
        observation_cause: 32'b0,
        observation_trap_value: 32'b0};
    regs_t regs_q, regs_d;
    logic divide_instruction;
    logic [31:0] divide_quotient_next;
    logic [32:0] divide_remainder_next;

    // One restoring step per cycle shares the arithmetic for DIV[U]/REM[U].
    // A zero divisor naturally produces all-one quotient and the dividend
    // remainder; suppress quotient negation for that architectural case.
    always_comb begin
        divide_remainder_next = {regs_q.divide_remainder, regs_q.divide_quotient[31]};
        divide_quotient_next = {regs_q.divide_quotient[30:0], 1'b0};
        if (divide_remainder_next >= {1'b0, regs_q.divide_divisor}) begin
            divide_remainder_next = divide_remainder_next - {1'b0, regs_q.divide_divisor};
            divide_quotient_next[0] = 1'b1;
        end
    end

    logic [4:0] rs1_index;
    logic [4:0] rs2_index;
    logic [4:0] rd_index;
    logic [31:0] rs1_data;
    logic [31:0] rs2_data;
    logic        register_write_enable;
    logic [4:0]  register_write_index;
    logic [31:0] register_write_data;
    logic        base_rs1_read;
    logic        base_rs2_read;
    logic        base_rd_write;
    logic [31:0] base_immediate;
    logic [31:0] base_alu_result;
    logic        base_alu_illegal;

    logic [6:0] opcode;
    logic [2:0] funct3;
    logic [6:0] funct7;
    logic [11:0] csr_address;
    logic [31:0] immediate_i;
    logic [31:0] immediate_s;
    logic [31:0] immediate_b;
    logic [31:0] immediate_u;
    logic [31:0] immediate_j;
    logic [31:0] execute_result;
    logic [31:0] execute_next_pc;
    logic [31:0] effective_address;
    logic [31:0] store_bus_data;
    logic [3:0]  access_mask;
    logic        decode_legal;
    logic        decode_rd_write;
    logic        branch_taken;
    logic        memory_load;
    logic        memory_store;
    logic        memory_aligned;
    logic        synchronous_trap;
    logic [31:0] trap_cause;
    logic [31:0] trap_value;
    logic        csr_legal;
    logic        csr_write;
    logic [31:0] csr_read_data;
    logic [31:0] csr_write_data;
    logic [31:0] csr_operand;
    logic [63:0] multiply_result;
    logic [31:0] loaded_value;
    logic [15:0] shifted_read_data;
    logic        pmon_csr_hit;
    logic [31:0] pmon_csr_read_data;
    logic        pmon_csr_commit;
    logic        inhibit_cycle;
    logic        inhibit_instret;
    logic [127:0] pmon_core_events;

    n2a_rv32_regfile u_register_file (
        .clk_i(clk_i),
        .rst_i(rst_i),
        .read_a_index_i(rs1_index),
        .read_a_data_o(rs1_data),
        .read_b_index_i(rs2_index),
        .read_b_data_o(rs2_data),
        .write_enable_i(register_write_enable),
        .write_index_i(register_write_index),
        .write_data_i(register_write_data)
    );

    n2d_rv32i_decode_alu u_base_decode_alu (
        .instruction_i(regs_q.instruction),
        .rs1_data_i(rs1_data),
        .rs2_data_i(rs2_data),
        .rs1_index_o(rs1_index),
        .rs2_index_o(rs2_index),
        .rd_index_o(rd_index),
        .rs1_read_o(base_rs1_read),
        .rs2_read_o(base_rs2_read),
        .rd_write_o(base_rd_write),
        .immediate_o(base_immediate),
        .alu_result_o(base_alu_result),
        .illegal_o(base_alu_illegal)
    );

    always_comb begin
        opcode = regs_q.instruction[6:0];
        funct3 = regs_q.instruction[14:12];
        funct7 = regs_q.instruction[31:25];
        divide_instruction = opcode == OPCODE_OP && funct7 == 7'b0000001 && funct3[2];
        csr_address = regs_q.instruction[31:20];
        immediate_i = {{20{regs_q.instruction[31]}}, regs_q.instruction[31:20]};
        immediate_s = {{20{regs_q.instruction[31]}}, regs_q.instruction[31:25], regs_q.instruction[11:7]};
        immediate_b = {{19{regs_q.instruction[31]}}, regs_q.instruction[31], regs_q.instruction[7],
                       regs_q.instruction[30:25], regs_q.instruction[11:8], 1'b0};
        immediate_u = {regs_q.instruction[31:12], 12'b0};
        immediate_j = {{11{regs_q.instruction[31]}}, regs_q.instruction[31], regs_q.instruction[19:12],
                       regs_q.instruction[20], regs_q.instruction[30:21], 1'b0};

        execute_result = 32'b0;
        execute_next_pc = regs_q.instruction_pc + 32'd4;
        effective_address = rs1_data + ((opcode == OPCODE_STORE) ? immediate_s : immediate_i);
        store_bus_data = rs2_data << {effective_address[1:0], 3'b000};
        access_mask = 4'b0000;
        decode_legal = 1'b0;
        decode_rd_write = 1'b0;
        branch_taken = 1'b0;
        memory_load = 1'b0;
        memory_store = 1'b0;
        memory_aligned = 1'b1;
        synchronous_trap = 1'b0;
        trap_cause = 32'b0;
        trap_value = 32'b0;
        csr_legal = 1'b0;
        csr_write = 1'b0;
        csr_read_data = 32'b0;
        csr_write_data = 32'b0;
        csr_operand = regs_q.instruction[14] ? {27'b0, rs1_index} : rs1_data;
        multiply_result = 64'b0;

        case (csr_address)
            12'h300: begin
                csr_legal = 1'b1;
                csr_read_data = regs_q.mstatus | 32'h0000_1800;
            end
            12'h301: begin csr_legal = 1'b1; csr_read_data = 32'h4000_1100; end
            12'h305: begin csr_legal = 1'b1; csr_read_data = regs_q.mtvec; end
            12'h340: begin csr_legal = 1'b1; csr_read_data = regs_q.mscratch; end
            12'h341: begin csr_legal = 1'b1; csr_read_data = regs_q.mepc; end
            12'h342: begin csr_legal = 1'b1; csr_read_data = regs_q.mcause; end
            12'h343: begin csr_legal = 1'b1; csr_read_data = regs_q.mtval; end
            12'hB00: begin csr_legal = 1'b1; csr_read_data = regs_q.mcycle[31:0]; end
            12'hB02: begin csr_legal = 1'b1; csr_read_data = regs_q.minstret[31:0]; end
            12'hB80: begin csr_legal = 1'b1; csr_read_data = regs_q.mcycle[63:32]; end
            12'hB82: begin csr_legal = 1'b1; csr_read_data = regs_q.minstret[63:32]; end
            default: begin
                csr_legal = pmon_csr_hit;
                csr_read_data = pmon_csr_read_data;
            end
        endcase

        // CSRRS/CSRRC suppress writes by encoded source index, not its value.
        case (funct3)
            3'b001, 3'b101: csr_write = 1'b1;
            3'b010, 3'b110: csr_write = rs1_index != 5'd0;
            3'b011, 3'b111: csr_write = rs1_index != 5'd0;
            default: csr_write = 1'b0;
        endcase
        case (funct3)
            3'b001, 3'b101: csr_write_data = csr_operand;
            3'b010, 3'b110: csr_write_data = csr_read_data | csr_operand;
            3'b011, 3'b111: csr_write_data = csr_read_data & ~csr_operand;
            default: csr_write_data = 32'b0;
        endcase
        if ((csr_address == 12'h301) && csr_write) csr_legal = 1'b0;

        case (opcode)
            OPCODE_LUI: begin
                decode_legal = 1'b1;
                decode_rd_write = rd_index != 5'd0;
                execute_result = immediate_u;
            end
            OPCODE_AUIPC: begin
                decode_legal = 1'b1;
                decode_rd_write = rd_index != 5'd0;
                execute_result = regs_q.instruction_pc + immediate_u;
            end
            OPCODE_JAL: begin
                decode_legal = 1'b1;
                decode_rd_write = rd_index != 5'd0;
                execute_result = regs_q.instruction_pc + 32'd4;
                execute_next_pc = regs_q.instruction_pc + immediate_j;
                if (execute_next_pc[1:0] != 2'b00) begin
                    synchronous_trap = 1'b1; trap_cause = 32'd0; trap_value = execute_next_pc;
                end
            end
            OPCODE_JALR: begin
                if (funct3 == 3'b000) begin
                    decode_legal = 1'b1;
                    decode_rd_write = rd_index != 5'd0;
                    execute_result = regs_q.instruction_pc + 32'd4;
                    execute_next_pc = (rs1_data + immediate_i) & 32'hFFFF_FFFE;
                    if (execute_next_pc[1:0] != 2'b00) begin
                        synchronous_trap = 1'b1; trap_cause = 32'd0; trap_value = execute_next_pc;
                    end
                end
            end
            OPCODE_BRANCH: begin
                case (funct3)
                    3'b000: begin decode_legal = 1'b1; branch_taken = rs1_data == rs2_data; end
                    3'b001: begin decode_legal = 1'b1; branch_taken = rs1_data != rs2_data; end
                    3'b100: begin decode_legal = 1'b1; branch_taken = $signed(rs1_data) < $signed(rs2_data); end
                    3'b101: begin decode_legal = 1'b1; branch_taken = $signed(rs1_data) >= $signed(rs2_data); end
                    3'b110: begin decode_legal = 1'b1; branch_taken = rs1_data < rs2_data; end
                    3'b111: begin decode_legal = 1'b1; branch_taken = rs1_data >= rs2_data; end
                    default: begin end
                endcase
                if (decode_legal && branch_taken) begin
                    execute_next_pc = regs_q.instruction_pc + immediate_b;
                    if (execute_next_pc[1:0] != 2'b00) begin
                        synchronous_trap = 1'b1; trap_cause = 32'd0; trap_value = execute_next_pc;
                    end
                end
            end
            OPCODE_LOAD: begin
                case (funct3)
                    3'b000, 3'b100: begin decode_legal = 1'b1; access_mask = 4'b0001 << effective_address[1:0]; end
                    3'b001, 3'b101: begin
                        decode_legal = 1'b1;
                        memory_aligned = !effective_address[0];
                        access_mask = effective_address[1] ? 4'b1100 : 4'b0011;
                    end
                    3'b010: begin
                        decode_legal = 1'b1;
                        memory_aligned = effective_address[1:0] == 2'b00;
                        access_mask = 4'b1111;
                    end
                    default: begin end
                endcase
                memory_load = decode_legal;
                if (decode_legal && !memory_aligned) begin
                    synchronous_trap = 1'b1; trap_cause = 32'd4; trap_value = effective_address;
                end
            end
            OPCODE_STORE: begin
                case (funct3)
                    3'b000: begin decode_legal = 1'b1; access_mask = 4'b0001 << effective_address[1:0]; end
                    3'b001: begin
                        decode_legal = 1'b1;
                        memory_aligned = !effective_address[0];
                        access_mask = effective_address[1] ? 4'b1100 : 4'b0011;
                    end
                    3'b010: begin
                        decode_legal = 1'b1;
                        memory_aligned = effective_address[1:0] == 2'b00;
                        access_mask = 4'b1111;
                    end
                    default: begin end
                endcase
                memory_store = decode_legal;
                if (decode_legal && !memory_aligned) begin
                    synchronous_trap = 1'b1; trap_cause = 32'd6; trap_value = effective_address;
                end
            end
            OPCODE_OP_IMM: begin
                decode_legal = !base_alu_illegal && base_rs1_read && !base_rs2_read &&
                    (base_immediate == immediate_i);
                decode_rd_write = base_rd_write;
                execute_result = base_alu_result;
            end
            OPCODE_OP: begin
                if (funct7 == 7'b0000001) begin
                    decode_rd_write = rd_index != 5'd0;
                    decode_legal = 1'b1;
                    case (funct3)
                        3'b000: begin
                            multiply_result = rs1_data * rs2_data;
                            execute_result = multiply_result[31:0];
                        end
                        3'b001: begin
                            multiply_result = $signed(rs1_data) * $signed(rs2_data);
                            execute_result = multiply_result[63:32];
                        end
                        3'b010: begin
                            multiply_result = $signed({{32{rs1_data[31]}}, rs1_data}) *
                                              $signed({32'b0, rs2_data});
                            execute_result = multiply_result[63:32];
                        end
                        3'b011: begin
                            multiply_result = rs1_data * rs2_data;
                            execute_result = multiply_result[63:32];
                        end
                        3'b100, 3'b101, 3'b110, 3'b111: execute_result = regs_q.divide_result;
                        default: begin decode_legal = 1'b0; execute_result = 32'b0; end
                    endcase
                end else begin
                    decode_legal = !base_alu_illegal && base_rs1_read && base_rs2_read;
                    decode_rd_write = base_rd_write;
                    execute_result = base_alu_result;
                end
            end
            OPCODE_MISC_MEM: begin
                decode_legal = funct3 == 3'b000;
            end
            OPCODE_SYSTEM: begin
                if (funct3 == 3'b000) begin
                    if (regs_q.instruction == 32'h0000_0073) begin
                        decode_legal = 1'b1; synchronous_trap = 1'b1; trap_cause = 32'd11;
                    end else if (regs_q.instruction == 32'h0010_0073) begin
                        decode_legal = 1'b1; synchronous_trap = 1'b1; trap_cause = 32'd3;
                    end else if (regs_q.instruction == 32'h3020_0073) begin
                        decode_legal = 1'b1;
                        execute_next_pc = regs_q.mepc;
                        if (regs_q.mepc[1:0] != 2'b00) begin
                            synchronous_trap = 1'b1; trap_cause = 32'd0; trap_value = regs_q.mepc;
                        end
                    end
                end else if ((funct3 != 3'b100) && csr_legal) begin
                    decode_legal = 1'b1;
                    decode_rd_write = rd_index != 5'd0;
                    execute_result = csr_read_data;
                end
            end
            default: begin end
        endcase

        if (!decode_legal) begin
            synchronous_trap = 1'b1;
            trap_cause = 32'd2;
            trap_value = regs_q.instruction;
        end

        case (regs_q.memory_address[1:0])
            2'd0: shifted_read_data = data_response_read_data_i[15:0];
            2'd1: shifted_read_data = data_response_read_data_i[23:8];
            2'd2: shifted_read_data = data_response_read_data_i[31:16];
            default: shifted_read_data = {8'b0, data_response_read_data_i[31:24]};
        endcase
        loaded_value = data_response_read_data_i;
        case (regs_q.memory_funct3)
            3'b000: loaded_value = {{24{shifted_read_data[7]}}, shifted_read_data[7:0]};
            3'b001: loaded_value = {{16{shifted_read_data[15]}}, shifted_read_data[15:0]};
            3'b010: loaded_value = data_response_read_data_i;
            3'b100: loaded_value = {24'b0, shifted_read_data[7:0]};
            3'b101: loaded_value = {16'b0, shifted_read_data[15:0]};
            default: loaded_value = 32'b0;
        endcase

        instruction_request_valid_o = !rst_i && enable_i && !halt_request_i &&
            (regs_q.state == STATE_FETCH_REQUEST);
        instruction_request_address_o = regs_q.pc;
        data_request_valid_o = !rst_i && enable_i && (regs_q.state == STATE_EXECUTE) &&
            (memory_load || memory_store) && !synchronous_trap;
        data_request_write_o = memory_store;
        data_request_address_o = effective_address;
        data_request_write_data_o = store_bus_data;
        data_request_byte_enable_o = memory_store ? access_mask : 4'b0000;

        register_write_enable = 1'b0;
        register_write_index = 5'b0;
        register_write_data = 32'b0;
        if ((regs_q.state == STATE_EXECUTE) && decode_legal && !synchronous_trap &&
            !memory_load && !memory_store && decode_rd_write &&
            (!divide_instruction || regs_q.divide_ready)) begin
            register_write_enable = 1'b1;
            register_write_index = rd_index;
            register_write_data = execute_result;
        end else if ((regs_q.state == STATE_DATA_RESPONSE) && data_response_valid_i &&
                     regs_q.memory_is_load && !data_response_error_i && (regs_q.memory_rd != 5'd0)) begin
            register_write_enable = 1'b1;
            register_write_index = regs_q.memory_rd;
            register_write_data = loaded_value;
        end
    end

    always_comb begin
        regs_d = regs_q;
        if (!inhibit_cycle) regs_d.mcycle = regs_q.mcycle + 64'd1;
        regs_d.observation_valid = 1'b0;
        regs_d.observation_rd_address = 5'b0;
        regs_d.observation_rd_write = 1'b0;
        regs_d.observation_rd_write_data = 32'b0;
        regs_d.observation_memory_valid = 1'b0;
        regs_d.observation_memory_write = 1'b0;
        regs_d.observation_memory_address = 32'b0;
        regs_d.observation_memory_read_data = 32'b0;
        regs_d.observation_memory_write_data = 32'b0;
        regs_d.observation_memory_read_mask = 4'b0;
        regs_d.observation_memory_write_mask = 4'b0;
        regs_d.observation_trap = 1'b0;
        regs_d.observation_cause = 32'b0;
        regs_d.observation_trap_value = 32'b0;

        case (regs_q.state)
            STATE_FETCH_REQUEST: begin
                if (halt_request_i) regs_d.state = STATE_HALTED;
                else if (enable_i && instruction_request_ready_i)
                    regs_d.state = STATE_FETCH_RESPONSE;
            end
            STATE_FETCH_RESPONSE: begin
                if (instruction_response_valid_i) begin
                    if (instruction_response_error_i) begin
                        regs_d.observation_valid = 1'b1;
                        regs_d.observation_order = regs_q.order;
                        regs_d.observation_pc = regs_q.pc;
                        regs_d.observation_instruction = 32'b0;
                        regs_d.observation_next_pc = regs_q.mtvec;
                        regs_d.observation_trap = 1'b1;
                        regs_d.observation_cause = 32'd1;
                        regs_d.observation_trap_value = regs_q.pc;
                        regs_d.mepc = regs_q.pc; regs_d.mcause = 32'd1; regs_d.mtval = regs_q.pc;
                        regs_d.mstatus[12:11] = 2'b11;
                        regs_d.mstatus[7] = regs_q.mstatus[3];
                        regs_d.mstatus[3] = 1'b0;
                        regs_d.pc = regs_q.mtvec; regs_d.order = regs_q.order + 64'd1;
                        regs_d.state = STATE_FETCH_REQUEST;
                    end else begin
                        regs_d.instruction = instruction_response_data_i;
                        regs_d.instruction_pc = regs_q.pc;
                        regs_d.divide_ready = 1'b0;
                        regs_d.state = STATE_EXECUTE;
                    end
                end
            end
            STATE_EXECUTE: begin
                if (synchronous_trap) begin
                    regs_d.observation_valid = 1'b1;
                    regs_d.observation_order = regs_q.order;
                    regs_d.observation_pc = regs_q.instruction_pc;
                    regs_d.observation_instruction = regs_q.instruction;
                    regs_d.observation_next_pc = regs_q.mtvec;
                    regs_d.observation_trap = 1'b1;
                    regs_d.observation_cause = trap_cause;
                    regs_d.observation_trap_value = trap_value;
                    regs_d.mepc = regs_q.instruction_pc; regs_d.mcause = trap_cause; regs_d.mtval = trap_value;
                    regs_d.mstatus[12:11] = 2'b11;
                    regs_d.mstatus[7] = regs_q.mstatus[3];
                    regs_d.mstatus[3] = 1'b0;
                    regs_d.pc = regs_q.mtvec; regs_d.order = regs_q.order + 64'd1;
                    regs_d.state = STATE_FETCH_REQUEST;
                end else if (divide_instruction && !regs_q.divide_ready) begin
                    regs_d.divide_quotient = (!funct3[0] && rs1_data[31]) ? -rs1_data : rs1_data;
                    regs_d.divide_divisor = (!funct3[0] && rs2_data[31]) ? -rs2_data : rs2_data;
                    regs_d.divide_remainder = '0;
                    regs_d.divide_count = '0;
                    regs_d.divide_negative_quotient = !funct3[0] &&
                        (rs1_data[31] ^ rs2_data[31]) && rs2_data != 0;
                    regs_d.divide_negative_remainder = !funct3[0] && rs1_data[31];
                    regs_d.state = STATE_DIVIDE;
                end else if (memory_load || memory_store) begin
                    if (enable_i && data_request_ready_i) begin
                        regs_d.memory_is_load = memory_load;
                        regs_d.memory_funct3 = funct3;
                        regs_d.memory_rd = rd_index;
                        regs_d.memory_address = effective_address;
                        regs_d.memory_write_data = store_bus_data;
                        regs_d.memory_mask = access_mask;
                        regs_d.memory_next_pc = execute_next_pc;
                        regs_d.state = STATE_DATA_RESPONSE;
                    end
                end else begin
                    regs_d.observation_valid = 1'b1;
                    regs_d.observation_order = regs_q.order;
                    regs_d.observation_pc = regs_q.instruction_pc;
                    regs_d.observation_instruction = regs_q.instruction;
                    regs_d.observation_next_pc = execute_next_pc;
                    regs_d.observation_rd_address = decode_rd_write ? rd_index : 5'b0;
                    regs_d.observation_rd_write = decode_rd_write;
                    regs_d.observation_rd_write_data = decode_rd_write ? execute_result : 32'b0;
                    if ((opcode == OPCODE_SYSTEM) && (funct3 != 3'b000) && csr_write) begin
                        case (csr_address)
                            12'h300: regs_d.mstatus = (csr_write_data & 32'h0000_0088) | 32'h0000_1800;
                            12'h305: regs_d.mtvec = csr_write_data & 32'hFFFF_FFFC;
                            12'h340: regs_d.mscratch = csr_write_data;
                            12'h341: regs_d.mepc = csr_write_data & 32'hFFFF_FFFC;
                            12'h342: regs_d.mcause = csr_write_data;
                            12'h343: regs_d.mtval = csr_write_data;
                            12'hB00: regs_d.mcycle = {regs_q.mcycle[63:32], csr_write_data};
                            12'hB80: regs_d.mcycle = {csr_write_data, regs_q.mcycle[31:0]};
                            default: begin end
                        endcase
                    end
                    if (regs_q.instruction == 32'h3020_0073) begin
                        regs_d.mstatus[12:11] = 2'b11;
                        regs_d.mstatus[3] = regs_q.mstatus[7];
                        regs_d.mstatus[7] = 1'b1;
                    end
                    regs_d.pc = execute_next_pc;
                    regs_d.order = regs_q.order + 64'd1;
                    if ((opcode == OPCODE_SYSTEM) && csr_write &&
                        (csr_address == 12'hB02)) begin
                        regs_d.minstret = {regs_q.minstret[63:32], csr_write_data};
                    end else if ((opcode == OPCODE_SYSTEM) && csr_write &&
                                 (csr_address == 12'hB82)) begin
                        regs_d.minstret = {csr_write_data, regs_q.minstret[31:0]};
                    end else if (!inhibit_instret) begin
                        regs_d.minstret = regs_q.minstret + 64'd1;
                    end
                    regs_d.state = halt_request_i ? STATE_HALTED : STATE_FETCH_REQUEST;
                end
            end
            STATE_DIVIDE: begin
                regs_d.divide_quotient = divide_quotient_next;
                regs_d.divide_remainder = divide_remainder_next[31:0];
                regs_d.divide_count = regs_q.divide_count + 5'd1;
                if (regs_q.divide_count == 5'd31) begin
                    if (funct3[1])
                        regs_d.divide_result = regs_q.divide_negative_remainder ?
                            -divide_remainder_next[31:0] : divide_remainder_next[31:0];
                    else
                        regs_d.divide_result = regs_q.divide_negative_quotient ?
                            -divide_quotient_next : divide_quotient_next;
                    regs_d.divide_ready = 1'b1;
                    regs_d.state = STATE_EXECUTE;
                end
            end
            STATE_DATA_RESPONSE: begin
                if (data_response_valid_i) begin
                    regs_d.observation_valid = 1'b1;
                    regs_d.observation_order = regs_q.order;
                    regs_d.observation_pc = regs_q.instruction_pc;
                    regs_d.observation_instruction = regs_q.instruction;
                    if (data_response_error_i) begin
                        regs_d.observation_next_pc = regs_q.mtvec;
                        regs_d.observation_trap = 1'b1;
                        regs_d.observation_cause = regs_q.memory_is_load ? 32'd5 : 32'd7;
                        regs_d.observation_trap_value = regs_q.memory_address;
                        regs_d.mepc = regs_q.instruction_pc;
                        regs_d.mcause = regs_q.memory_is_load ? 32'd5 : 32'd7;
                        regs_d.mtval = regs_q.memory_address;
                        regs_d.mstatus[12:11] = 2'b11;
                        regs_d.mstatus[7] = regs_q.mstatus[3];
                        regs_d.mstatus[3] = 1'b0;
                        regs_d.pc = regs_q.mtvec;
                    end else begin
                        regs_d.observation_next_pc = regs_q.memory_next_pc;
                        regs_d.observation_rd_address = regs_q.memory_is_load ? regs_q.memory_rd : 5'b0;
                        regs_d.observation_rd_write = regs_q.memory_is_load && (regs_q.memory_rd != 5'd0);
                        regs_d.observation_rd_write_data = regs_q.memory_is_load && (regs_q.memory_rd != 5'd0)
                            ? loaded_value : 32'b0;
                        regs_d.observation_memory_valid = 1'b1;
                        regs_d.observation_memory_write = !regs_q.memory_is_load;
                        regs_d.observation_memory_address = regs_q.memory_address;
                        regs_d.observation_memory_read_data = regs_q.memory_is_load
                            ? data_response_read_data_i : 32'b0;
                        regs_d.observation_memory_write_data = regs_q.memory_is_load
                            ? 32'b0 : regs_q.memory_write_data;
                        regs_d.observation_memory_read_mask = regs_q.memory_is_load ? regs_q.memory_mask : 4'b0;
                        regs_d.observation_memory_write_mask = regs_q.memory_is_load ? 4'b0 : regs_q.memory_mask;
                        regs_d.pc = regs_q.memory_next_pc;
                        if (!inhibit_instret) regs_d.minstret = regs_q.minstret + 64'd1;
                    end
                    regs_d.order = regs_q.order + 64'd1;
                    regs_d.state = halt_request_i ? STATE_HALTED : STATE_FETCH_REQUEST;
                end
            end
            STATE_HALTED: begin
                if (reset_pc_request_i) regs_d.pc = 32'b0;
                if (resume_i) regs_d.state = STATE_FETCH_REQUEST;
            end
            default: regs_d.state = STATE_HALTED;
        endcase
    end

    `N2A_DFF_RST_VAL(regs_q, regs_d, clk_i, rst_i, REGS_RESET)

    // Core-owned PMON events by ID; the platform supplies the cache, memory
    // and uncached-access events. A CSR write commits on its retirement edge.
    always_comb begin
        pmon_csr_commit = (regs_q.state == STATE_EXECUTE) && !synchronous_trap &&
            (opcode == OPCODE_SYSTEM) && (funct3 != 3'b000) && csr_write;
        pmon_core_events = 128'b0;
        pmon_core_events[1] = 1'b1;
        pmon_core_events[2] = regs_d.observation_valid && !regs_d.observation_trap;
        pmon_core_events[3] =
            ((regs_q.state == STATE_FETCH_REQUEST) && instruction_request_valid_o &&
             !instruction_request_ready_i) ||
            ((regs_q.state == STATE_FETCH_RESPONSE) && !instruction_response_valid_i);
        pmon_core_events[4] = (regs_q.state == STATE_DATA_RESPONSE) && !data_response_valid_i;
        pmon_core_events[6] = regs_q.state == STATE_DIVIDE;
        pmon_core_events[8] = data_request_valid_o && !data_request_ready_i;
        pmon_core_events[9] = (regs_q.state == STATE_EXECUTE) && !synchronous_trap &&
            (((opcode == OPCODE_BRANCH) && branch_taken) ||
             (opcode == OPCODE_JAL) || (opcode == OPCODE_JALR));
        pmon_core_events[10] = regs_d.observation_valid && regs_d.observation_trap;
        pmon_core_events[76] = regs_q.state == STATE_HALTED;
    end

    n2d_pmon u_pmon (
        .clk_i(clk_i),
        .rst_i(rst_i),
        .events_i(pmon_core_events | pmon_platform_events_i),
        .csr_address_i(regs_q.instruction[31:20]),
        .csr_hit_o(pmon_csr_hit),
        .csr_read_data_o(pmon_csr_read_data),
        .csr_write_i(pmon_csr_commit),
        .csr_write_data_i(csr_write_data),
        .inhibit_cycle_o(inhibit_cycle),
        .inhibit_instret_o(inhibit_instret),
        .events_o(pmon_events_o)
    );
    assign observation_valid_o = regs_q.observation_valid;
    assign observation_order_o = regs_q.observation_order;
    assign observation_pc_o = regs_q.observation_pc;
    assign observation_instruction_o = regs_q.observation_instruction;
    assign observation_next_pc_o = regs_q.observation_next_pc;
    assign observation_rd_address_o = regs_q.observation_rd_address;
    assign observation_rd_write_o = regs_q.observation_rd_write;
    assign observation_rd_write_data_o = regs_q.observation_rd_write_data;
    assign observation_memory_valid_o = regs_q.observation_memory_valid;
    assign observation_memory_write_o = regs_q.observation_memory_write;
    assign observation_memory_address_o = regs_q.observation_memory_address;
    assign observation_memory_read_data_o = regs_q.observation_memory_read_data;
    assign observation_memory_write_data_o = regs_q.observation_memory_write_data;
    assign observation_memory_read_mask_o = regs_q.observation_memory_read_mask;
    assign observation_memory_write_mask_o = regs_q.observation_memory_write_mask;
    assign observation_trap_o = regs_q.observation_trap;
    assign observation_cause_o = regs_q.observation_cause;
    assign observation_trap_value_o = regs_q.observation_trap_value;

    assign halt_ack_o = regs_q.state == STATE_HALTED;
endmodule
