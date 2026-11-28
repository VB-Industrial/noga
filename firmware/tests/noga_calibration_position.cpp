// Run the real calibration state machine and service against a synthetic plant.
#include "calibration_service.hpp"
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdio>
static ruka3::JointCalibration cal(6,65536,1,65536,834);
static double position, velocity, acceleration_per_amp, damping;
static float current;
static bool enabled, saved;
static unsigned saves;
ruka3::JointCalibration& joint_calibration_instance(){ return cal; }
std::uint16_t calibration_board_raw(){
    auto ticks=static_cast<long>(std::llround(position*65536/6.28318530718));
    return static_cast<std::uint16_t>((ticks%65536+65536)%65536);
}
float calibration_board_angle(){ return position; }
float calibration_board_velocity(){ assert(false && "man_cal 5 must not read motor speed"); return 100; }
bool calibration_board_available(){ return true; }
bool calibration_board_enable(){ enabled=true; return true; }
void calibration_board_disable(){ enabled=false; current=0; }
void calibration_board_current(float value){ current=value; }
void calibration_board_sync(){}
extern "C" bool encoder_calibration_storage_load(uint8_t,encoder_calibration_data*){ return false; }
extern "C" bool encoder_calibration_storage_save(uint8_t,encoder_calibration_data* data){
    assert(!enabled && "PWM must be off before blocking EEPROM write");
    assert(data->point_count==256 && data->zero_valid);
    saved=true; ++saves; return true;
}
static void teach(int a,int b){
    cal.core().initialize(6,false,0,65536,65536,834);
    position=a*6.28318530718/65536;
    velocity=0;
    assert(calibration_manual_command(1,0));
    assert(calibration_manual_command(2,0));
    position=(a+b)*0.5*6.28318530718/65536;
    assert(calibration_manual_command(3,0));
    position=b*6.28318530718/65536;
    assert(calibration_manual_command(4,0));
    assert(calibration_manual_command(5,0));
}
int main(){
 for(double accel : {20.,100.,500.}) for(int direction : {1,-1}){
    saved=false;
    acceleration_per_amp=accel;
    damping=8.;
    const int a=direction>0?10000:40000;
    const int b=direction>0?40000:10000;
    teach(a,b);
    double peak_speed=0, min_position=position, max_position=position;
    unsigned now;
    for(now=1;now<120000 && !saved;++now){
        const float previous_current=current;
        calibration_service_update(now);
        assert(std::fabs(current)<=2.00001F);
        assert(std::fabs(current)<=std::fabs(previous_current)+.00101F);
        const double actual_current=enabled?current:0;
        velocity+=(acceleration_per_amp*actual_current-damping*velocity)*.001;
        position+=velocity*.001;
        peak_speed=std::max(peak_speed,std::fabs(velocity));
        min_position=std::min(min_position,position);
        max_position=std::max(max_position,position);
        if(cal.core().state()==EncoderCalibrationState::Failed){
            std::printf("FAILED accel=%.0f direction=%d state=%d error=%d raw=%u t=%u\n",accel,direction,cal.core().failure_state(),int(cal.core().error()),calibration_board_raw(),now);
            return 1;
        }
    }
    assert(saved && !enabled);
    assert(peak_speed < 0.4);
    assert(cal.core().state()==EncoderCalibrationState::Complete);
    assert(min_position>=10000*6.28318530718/65536-.02);
    assert(max_position<=40000*6.28318530718/65536+.02);
    std::printf("PASS accel=%.0f direction=%d time=%.3fs peak_speed=%.3f rad/s; saved with PWM off\n",accel,direction,now*.001,peak_speed);
    calibration_cancel();
 }
 assert(saves==6);
 // A stationary encoder lets the tracking error grow: hit the 2 A cap softly.
 teach(10000,40000);
 for(unsigned now=1;now<=5000;++now){
    const float before=current;
    calibration_service_update(now);
    assert(std::fabs(current)<=2.00001F);
    assert(std::fabs(current)<=std::fabs(before)+.00101F);
 }
 assert(std::fabs(current)>1.999F);
 calibration_cancel();
 assert(!enabled && calibration_current_target()==0);
 // Cancellation is independent of the plant or the motor-speed estimator.
 teach(10000,40000);
 calibration_service_update(1);
 calibration_cancel();
 assert(!enabled && calibration_current_target()==0);
}
