#include "vse_logique.h"

namespace vse {

namespace {

// Rétablissement local : seulement si la coupure venait du solde et qu'il y a de nouveau du crédit.
bool restore_after_credit(MeterState* state) {
  if (!state->relay_on && state->cut_reason == kCutCredit && state->balance_kwh > 0) {
    state->relay_on = true;
    state->cut_reason = kCutNone;
    return true;
  }
  return false;
}

}  // namespace

KeypadResult enter_code(MeterState* state, const uint8_t key[32], const char* digits) {
  KeypadResult result = {KeypadOutcome::kInvalid, 0, 0.0, 0};
  if (state->keypad_failures >= kMaxKeypadFailures) {
    result.outcome = KeypadOutcome::kLocked;
    return result;
  }
  DecodedCode code;
  CodeStatus status = decode_code(key, digits, &code);
  if (status == CodeStatus::kWrongLength) {
    result.outcome = KeypadOutcome::kWrongLength;
    result.remaining_attempts = kMaxKeypadFailures - state->keypad_failures;
    return result;
  }
  if (status != CodeStatus::kOk) {
    ++state->keypad_failures;
    result.outcome = state->keypad_failures >= kMaxKeypadFailures ? KeypadOutcome::kLocked : KeypadOutcome::kInvalid;
    result.remaining_attempts = kMaxKeypadFailures - state->keypad_failures;
    return result;
  }
  state->keypad_failures = 0;
  result.sequence = code.sequence;
  if (state->ledger.is_used(code.sequence)) {
    result.outcome = KeypadOutcome::kAlreadyUsed;
    return result;
  }
  if (!add_unique(state->pending_keypad, &state->pending_keypad_count, kMaxPendingKeypad, code.sequence)) {
    result.outcome = KeypadOutcome::kFull;
    return result;
  }
  state->ledger.mark_used(code.sequence);
  result.energy_kwh = code.energy_wh / 1000.0;
  state->balance_kwh += result.energy_kwh;
  restore_after_credit(state);
  result.outcome = KeypadOutcome::kCredited;
  return result;
}

bool consume(MeterState* state, double delta_kwh) {
  if (delta_kwh <= 0) return false;
  state->energy_kwh += delta_kwh;
  state->balance_kwh -= delta_kwh;
  if (state->balance_kwh > 0) return false;
  state->balance_kwh = 0;
  if (!state->relay_on) return false;
  state->relay_on = false;  // coupure locale immédiate, même sans réseau
  state->cut_reason = kCutCredit;
  return true;
}

ReplyEffects apply_reply(MeterState* state, const Reply& reply) {
  ReplyEffects effects = {0.0, 0, false, 0};
  bool relay_before = state->relay_on;

  for (int i = 0; i < reply.credit_count; ++i) {
    const ReplyCredit& credit = reply.credits[i];
    if (credit.id == 0 || contains(state->applied_credits, state->applied_credit_count, credit.id)) continue;
    if (!add_unique(state->applied_credits, &state->applied_credit_count, kMaxCredits, credit.id)) continue;
    if (credit.token_sequence && state->ledger.is_used(credit.token_sequence)) {
      ++effects.ignored_credits;  // ces kWh sont déjà arrivés par le code de secours
      continue;
    }
    state->balance_kwh += credit.energy_kwh;
    effects.credited_kwh += credit.energy_kwh;
    if (credit.token_sequence) state->ledger.mark_used(credit.token_sequence);  // le code ne servira plus
  }
  // Un crédit qui n'est plus proposé a été confirmé par le serveur : inutile de l'accuser encore.
  if (reply.credits_listed) {
    for (uint16_t i = 0; i < state->applied_credit_count;) {
      bool listed = false;
      for (int j = 0; j < reply.credit_count; ++j) listed = listed || reply.credits[j].id == state->applied_credits[i];
      if (listed) {
        ++i;
      } else {
        remove_value(state->applied_credits, &state->applied_credit_count, state->applied_credits[i]);
      }
    }
  }
  for (int i = 0; i < reply.keypad_ack_count; ++i) {
    uint16_t before = state->pending_keypad_count;
    remove_value(state->pending_keypad, &state->pending_keypad_count, reply.keypad_acks[i]);
    if (state->pending_keypad_count < before) ++effects.keypad_confirmed;
  }

  if (reply.has_relay_command) {
    bool executed = true;
    if (reply.relay_on) {
      if (state->balance_kwh > 0) {
        state->relay_on = true;
        state->cut_reason = kCutNone;
      } else {
        executed = false;  // jamais de courant sans crédit local, quoi qu'en dise le réseau
      }
    } else {
      state->relay_on = false;
      state->cut_reason = reply.isolation ? kCutRemote : kCutCredit;
    }
    if (executed && reply.command_from_subscriber) remember_command(state, reply.command_id);
  }
  restore_after_credit(state);
  effects.relay_changed = state->relay_on != relay_before;
  return effects;
}

}  // namespace vse
