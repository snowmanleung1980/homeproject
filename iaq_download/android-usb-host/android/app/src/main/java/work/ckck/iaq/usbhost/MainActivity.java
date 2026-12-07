package work.ckck.iaq.usbhost;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
  @Override
  public void onCreate(Bundle savedInstanceState) {
    registerPlugin(IaqUsbHostPlugin.class);
    super.onCreate(savedInstanceState);
  }
}
